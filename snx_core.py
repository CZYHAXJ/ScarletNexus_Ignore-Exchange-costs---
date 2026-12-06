# -*- coding: utf-8 -*-
"""Scarlet Nexus live-process toolkit.

Reads / writes the running game's memory through Win32 APIs. Deliberately
small and dependency-free (ctypes only). No administrator rights required:
the game runs in the same user session at the same integrity level.

Nothing here patches anything on its own -- it is the plumbing used by
snx_exchange.py.
"""
import ctypes
import ctypes.wintypes as wt
import re
import struct
import sys
import time

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
psapi = ctypes.WinDLL('psapi', use_last_error=True)

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04
PAGE_EXECUTE_READWRITE = 0x40
PAGE_EXECUTE_READ = 0x20

TH32CS_SNAPPROCESS = 0x00000002
LIST_MODULES_ALL = 0x03
MAX_PATH = 260

k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.CloseHandle.argtypes = [wt.HANDLE]
k32.ReadProcessMemory.restype = wt.BOOL
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.WriteProcessMemory.restype = wt.BOOL
k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.VirtualAllocEx.restype = ctypes.c_void_p
k32.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
                               wt.DWORD, wt.DWORD]
k32.VirtualFreeEx.restype = wt.BOOL
k32.VirtualFreeEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD]
class MODULEINFO(ctypes.Structure):
    _fields_ = [('lpBaseOfDll', ctypes.c_void_p),
                ('SizeOfImage', wt.DWORD),
                ('EntryPoint', ctypes.c_void_p)]


psapi.EnumProcessModulesEx.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD,
                                       ctypes.POINTER(wt.DWORD), wt.DWORD]
psapi.EnumProcessModulesEx.restype = wt.BOOL
psapi.GetModuleInformation.argtypes = [wt.HANDLE, wt.HMODULE,
                                       ctypes.POINTER(MODULEINFO), wt.DWORD]
psapi.GetModuleInformation.restype = wt.BOOL
psapi.GetModuleFileNameExW.argtypes = [wt.HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD]
psapi.GetModuleFileNameExW.restype = wt.DWORD


class SnxError(RuntimeError):
    pass


def token_integrity():
    """Return the current process integrity RID (0x1000 low, 0x2000 medium,
    0x3000 high) or a string describing why it could not be read."""
    adv = ctypes.WinDLL('advapi32', use_last_error=True)
    adv.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD,
                                     ctypes.POINTER(wt.HANDLE)]
    adv.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int,
                                        ctypes.c_void_p, wt.DWORD,
                                        ctypes.POINTER(wt.DWORD)]
    adv.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
    adv.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    adv.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wt.DWORD]
    adv.GetSidSubAuthority.restype = ctypes.POINTER(wt.DWORD)
    tok = wt.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008,
                                ctypes.byref(tok)):
        return 'open-token-failed(%d)' % ctypes.get_last_error()
    try:
        class SAA(ctypes.Structure):
            _fields_ = [('Sid', ctypes.c_void_p), ('Attributes', wt.DWORD)]

        class TML(ctypes.Structure):
            _fields_ = [('Label', SAA)]

        buf = ctypes.create_string_buffer(256)
        ln = wt.DWORD(0)
        if not adv.GetTokenInformation(tok, 25, buf, 256, ctypes.byref(ln)):
            return 'get-token-info-failed(%d)' % ctypes.get_last_error()
        sid = ctypes.cast(buf, ctypes.POINTER(TML)).contents.Label.Sid
        count = adv.GetSidSubAuthorityCount(sid).contents
        return adv.GetSidSubAuthority(sid, count.value - 1).contents
    finally:
        k32.CloseHandle(tok)


class Section(object):
    def __init__(self, name, va, vsize, rawsize):
        self.name = name
        self.va = va          # RVA
        self.vsize = vsize
        self.rawsize = rawsize

    def __repr__(self):
        return '<%s rva=0x%X vsize=0x%X>' % (self.name, self.va, self.vsize)


class Module(object):
    def __init__(self, name, path, base, size):
        self.name = name
        self.path = path
        self.base = base
        self.size = size
        self._sections = None

    def __repr__(self):
        return '<Module %s base=0x%X size=0x%X>' % (self.name, self.base, self.size)


class SnxProcess(object):
    """Handle to the running game."""

    TARGET = 'ScarletNexus-Win64-Shipping'

    def __init__(self, pid):
        self.pid = pid
        self.handle = None
        self.modules = []
        self.main = None
        self._open()

    # ---------------- lifecycle ----------------
    def _open(self):
        access = (PROCESS_QUERY_INFORMATION | PROCESS_VM_READ |
                  PROCESS_VM_WRITE | PROCESS_VM_OPERATION)
        h = k32.OpenProcess(access, False, self.pid)
        if not h:
            raise SnxError('OpenProcess failed, err=%d' % ctypes.get_last_error())
        self.handle = h
        self._enum_modules()

    def close(self):
        if self.handle:
            k32.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    @classmethod
    def find_pid(cls, name=None):
        name = (name or cls.TARGET).lower()
        class PE32(ctypes.Structure):
            _fields_ = [('dwSize', wt.DWORD), ('cntUsage', wt.DWORD),
                        ('th32ProcessID', wt.DWORD),
                        ('th32DefaultHeapID', ctypes.POINTER(ctypes.c_ulong)),
                        ('th32ModuleID', wt.DWORD), ('cntThreads', wt.DWORD),
                        ('th32ParentProcessID', wt.DWORD),
                        ('pcPriClassBase', ctypes.c_long), ('dwFlags', wt.DWORD),
                        ('szExeFile', ctypes.c_char * MAX_PATH)]

        k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == wt.HANDLE(-1).value:
            raise SnxError('CreateToolhelp32Snapshot failed')
        entry = PE32()
        entry.dwSize = ctypes.sizeof(PE32)
        found = []
        try:
            ok = k32.Process32First(snap, ctypes.byref(entry))
            while ok:
                exe = entry.szExeFile.decode('mbcs', 'replace').lower()
                if name in exe:
                    found.append((entry.th32ProcessID, exe))
                ok = k32.Process32Next(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)
        return found

    @classmethod
    def attach(cls, name=None):
        found = cls.find_pid(name)
        if not found:
            raise SnxError('game process not found (is Scarlet Nexus running?)')
        # the -Shipping exe is the real game; prefer it if several match
        found.sort(key=lambda t: 0 if 'shipping' in t[1] else 1)
        return cls(found[0][0])

    # ---------------- modules ----------------
    def _enum_modules(self):
        needed = wt.DWORD(0)
        if not psapi.EnumProcessModulesEx(self.handle, None, 0,
                                          ctypes.byref(needed), LIST_MODULES_ALL):
            raise SnxError('EnumProcessModulesEx(size) failed, err=%d'
                           % ctypes.get_last_error())
        count = needed.value // ctypes.sizeof(wt.HMODULE)
        arr = (wt.HMODULE * count)()
        if not psapi.EnumProcessModulesEx(self.handle, arr, needed.value,
                                          ctypes.byref(needed), LIST_MODULES_ALL):
            raise SnxError('EnumProcessModulesEx failed, err=%d'
                           % ctypes.get_last_error())
        self.modules = []
        for hmod in arr:
            info = MODULEINFO()
            if not psapi.GetModuleInformation(self.handle, hmod,
                                              ctypes.byref(info),
                                              ctypes.sizeof(info)):
                continue
            buf = ctypes.create_unicode_buffer(1024)
            psapi.GetModuleFileNameExW(self.handle, hmod, buf, 1024)
            path = buf.value
            name = path.rsplit('\\', 1)[-1]
            m = Module(name, path, info.lpBaseOfDll, info.SizeOfImage)
            self.modules.append(m)
            if name.lower() == (self.TARGET + '.exe').lower():
                self.main = m
        if self.main is None:
            # fall back: first module is the executable image
            self.main = self.modules[0] if self.modules else None
        if self.main is None:
            raise SnxError('main module not found')

    def module(self, name_part):
        for m in self.modules:
            if name_part.lower() in m.name.lower():
                return m
        return None

    # ---------------- raw memory ----------------
    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        if not k32.ReadProcessMemory(self.handle, ctypes.c_void_p(addr), buf,
                                     size, ctypes.byref(got)):
            raise SnxError('ReadProcessMemory 0x%X (0x%X bytes) failed, err=%d'
                           % (addr, size, ctypes.get_last_error()))
        if got.value != size:
            raise SnxError('short read at 0x%X: %d/%d' % (addr, got.value, size))
        return buf.raw

    def try_read(self, addr, size):
        try:
            return self.read(addr, size)
        except SnxError:
            return None

    def write(self, addr, data):
        data = bytes(data)
        buf = ctypes.create_string_buffer(data, len(data))
        done = ctypes.c_size_t(0)
        if not k32.WriteProcessMemory(self.handle, ctypes.c_void_p(addr), buf,
                                      len(data), ctypes.byref(done)):
            raise SnxError('WriteProcessMemory 0x%X failed, err=%d'
                           % (addr, ctypes.get_last_error()))
        return done.value == len(data)

    def alloc(self, size, prot=PAGE_EXECUTE_READWRITE):
        p = k32.VirtualAllocEx(self.handle, None, size,
                               MEM_COMMIT | MEM_RESERVE, prot)
        if not p:
            raise SnxError('VirtualAllocEx failed, err=%d' % ctypes.get_last_error())
        return p

    def free(self, addr):
        if addr:
            k32.VirtualFreeEx(self.handle, ctypes.c_void_p(addr), 0, MEM_RELEASE)

    # ---------------- PE sections ----------------
    def sections(self, module=None):
        module = module or self.main
        if module._sections is not None:
            return module._sections
        hdr = self.read(module.base, 0x1000)
        if hdr[:2] != b'MZ':
            raise SnxError('bad MZ header')
        e_lfanew = struct.unpack_from('<I', hdr, 0x3C)[0]
        if hdr[e_lfanew:e_lfanew + 4] != b'PE\0\0':
            raise SnxError('bad PE header')
        nsec = struct.unpack_from('<H', hdr, e_lfanew + 6)[0]
        optsize = struct.unpack_from('<H', hdr, e_lfanew + 20)[0]
        sec_off = e_lfanew + 24 + optsize
        out = []
        for i in range(nsec):
            off = sec_off + i * 40
            name = hdr[off:off + 8].rstrip(b'\0').decode('ascii', 'replace')
            vsize, va, rawsize = struct.unpack_from('<III', hdr, off + 8)
            out.append(Section(name, va, vsize, rawsize))
        module._sections = out
        return out

    def section_bytes(self, name, module=None):
        module = module or self.main
        for s in self.sections(module):
            if s.name == name:
                va = s.vsize or s.rawsize
                return self.read(module.base + s.va, va)
        raise SnxError('section %s not found' % name)

    # ---------------- AOB scan ----------------
    @staticmethod
    def parse_pattern(text):
        """'48 8B ?? 89' -> (bytes, mask) where mask[i]==1 means 'must match'.

        CE / AOB convention: '??' (or '?') is ONE wildcard BYTE, not two.
        """
        toks = text.split()
        pat = bytearray()
        mask = bytearray()
        for t in toks:
            if t in ('?', '??', '**', 'xx'):
                pat.append(0)
                mask.append(0)
            else:
                val = int(t, 16)
                if not 0 <= val <= 0xFF:
                    raise ValueError('bad byte %r' % t)
                pat.append(val)
                mask.append(1)
        if not pat:
            raise ValueError('empty pattern')
        return bytes(pat), bytes(mask)

    @staticmethod
    def _scan_blob(blob, pat, mask, base, out, limit=512):
        plen = len(pat)
        if plen == 0 or len(blob) < plen:
            return
        # anchor on the longest run of fixed bytes for speed
        best_start, best_len = 0, 0
        run_start = None
        for i in range(plen):
            if mask[i]:
                if run_start is None:
                    run_start = i
            else:
                if run_start is not None:
                    if i - run_start > best_len:
                        best_start, best_len = run_start, i - run_start
                    run_start = None
        if run_start is not None and plen - run_start > best_len:
            best_start, best_len = run_start, plen - run_start
        if best_len == 0:
            # all wildcards: brute force is pointless, refuse
            return
        anchor = pat[best_start:best_start + best_len]
        idx = blob.find(anchor)
        while idx != -1 and len(out) < limit:
            start = idx - best_start
            if start >= 0 and start + plen <= len(blob):
                ok = True
                for j in range(plen):
                    if mask[j] and blob[start + j] != pat[j]:
                        ok = False
                        break
                if ok:
                    out.append(base + start)
            idx = blob.find(anchor, idx + 1)

    def aob_scan(self, pattern_text, section='.text', module=None, limit=512):
        module = module or self.main
        pat, mask = self.parse_pattern(pattern_text)
        if section:
            blob = self.section_bytes(section, module)
            hits = []
            self._scan_blob(blob, pat, mask, module.base +
                            next(s for s in self.sections(module)
                                 if s.name == section).va, hits, limit)
            return hits
        # whole module image, section by section (avoids unmapped gaps)
        hits = []
        for s in self.sections(module):
            if not s.va:
                continue
            try:
                blob = self.read(module.base + s.va, s.vsize or s.rawsize)
            except SnxError:
                continue
            self._scan_blob(blob, pat, mask, module.base + s.va, hits, limit)
        return hits


# ---------------------------------------------------------------- self test
def _main(argv):
    if len(argv) < 2:
        print('usage: snx_core.py info | scan <aob> | selfcheck')
        return 2
    cmd = argv[1]
    proc = SnxProcess.attach()
    try:
        print('pid=%d  main=%s  base=0x%X  size=0x%X'
              % (proc.pid, proc.main.name, proc.main.base, proc.main.size))
        if cmd == 'info':
            for s in proc.sections():
                print('  %-10s rva=0x%08X vsize=0x%08X raw=0x%08X'
                      % (s.name, s.va, s.vsize, s.rawsize))
            print('modules: %d' % len(proc.modules))
            for m in proc.modules[:12]:
                print('   %-40s 0x%X 0x%X' % (m.name, m.base, m.size))
            return 0
        if cmd == 'scan':
            t0 = time.time()
            hits = proc.aob_scan(argv[2])
            print('pattern=%r hits=%d  %.3fs' % (argv[2], len(hits), time.time() - t0))
            for h in hits[:20]:
                print('   0x%X  (rva 0x%X)' % (h, h - proc.main.base))
            return 0
        if cmd == 'selfcheck':
            # locate the module entry point through PE headers and confirm
            # the scanner finds exactly that address from its own bytes
            hdr = proc.read(proc.main.base, 0x1000)
            e_lfanew = struct.unpack_from('<I', hdr, 0x3C)[0]
            entry_rva = struct.unpack_from('<I', hdr, e_lfanew + 24 + 16)[0]
            entry = proc.main.base + entry_rva
            sec = None
            for s in proc.sections():
                if s.va <= entry_rva < s.va + (s.vsize or s.rawsize):
                    sec = s
                    break
            print('entry=0x%X (rva 0x%X) in section %s'
                  % (entry, entry_rva, sec.name if sec else '?'))
            probe = proc.read(entry, 32)
            pat = ' '.join('%02X' % b for b in probe[:16])
            t0 = time.time()
            hits = proc.aob_scan(pat, section=sec.name if sec else None)
            dt = time.time() - t0
            print('pattern=%s' % pat)
            print('hits=%d  %.3fs  %s' % (len(hits), dt,
                                          ['0x%X' % h for h in hits[:8]]))
            good = entry in hits
            print('SELFCHECK', 'PASS' if good else 'FAIL')
            return 0 if good else 1
        if cmd == 'bench':
            # timing check: scan .text for 16 bytes taken from its middle
            s = next(x for x in proc.sections() if x.name == '.text')
            mid = proc.main.base + s.va + s.vsize // 2
            probe = proc.read(mid, 16)
            pat = ' '.join('%02X' % b for b in probe)
            t0 = time.time()
            hits = proc.aob_scan(pat, section='.text')
            dt = time.time() - t0
            print('.text vsize=0x%X  scanned %.3fs  hits=%d  %s'
                  % (s.vsize, dt, len(hits), ['0x%X' % h for h in hits[:5]]))
            return 0 if mid in hits else 1
    finally:
        proc.close()
    return 2


if __name__ == '__main__':
    sys.exit(_main(sys.argv))
