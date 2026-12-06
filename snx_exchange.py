# -*- coding: utf-8 -*-
"""Scarlet Nexus - shop exchange ignores material requirements AND is free.

Standalone re-implementation of the "Ignore Exchange Costs" idea from
DhaosCollider's community Cheat Engine table (FearlessRevolution), fixed so
that nothing is actually charged.

The game's exchange validator (build 8358165, RVA 0x113A94B for the pattern
below) looks like this:

    mov   rcx,[rsi+3A0]              ; inventory
    lea   rdx,[rsp+34]
    call  0xFBAAB0                   ; count1 = CountOf(slot1)
    ...                              ; count2, count3
    cmp   r12d,[rsp+3C]              ; count1 vs need1   <-- A
    jl    fail
    cmp   edi,[rsp+48]
    jl    fail
    cmp   eax,[rsp+54]
    jl    fail
    call  0xED4500                   ; *** charge ***   <-- B
    sub   r12d,eax
    cmp   r12d,[rsp+3C]
    jge   ok                         ;                   <-- C
    ...

Two facts matter:

* 0xED4500 reads only the slot's 8-byte item id -- NOT the need field -- and
  looks the recipe up itself.  Zeroing the need therefore bypasses the check
  but still charges the player (that was the original table's behaviour).
* The check and the charge are separate.

So this project patches nine tiny spots and nothing else:

    A) three `jl fail`            -> 66 90            (never reject)
    B) three `call 0xED4500`      -> B8 00 00 00 00   (mov eax,0: charge nothing)
    C) three `jge ok`             -> EB               (jge -> jmp: always succeed)

No code cave, no allocation, no need to touch the required amounts.
Memory only: no save file, no game file, no registry, no admin rights.
Quitting the game reverts everything.
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from snx_core import SnxProcess, SnxError  # noqa: E402

# 29-byte signature covering the whole comparison block; unique in .text
SITE_PATTERN = ('8B D8 44 3B 64 24 3C 7C ?? 3B 7C 24 48 7C ?? '
                '3B 44 24 54 7C ?? 48 8D 54 24 34 48 8B CE')

NOP2 = b'\x66\x90'
MOV_EAX_0 = b'\xB8\x00\x00\x00\x00'     # mov eax,0 (does not touch flags)
JMP8 = b'\xEB'


def _data_dir():
    """Writable place for state/log files.

    Always %LOCALAPPDATA%: a PyInstaller one-file exe unpacks into a temp
    folder that disappears on exit, and source runs should not litter the
    repo. Same location for both, so state is shared.
    """
    base = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'),
                        'ScarletNexusExchange')
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        pass
    return base


DATA_DIR = _data_dir()
STATE = os.path.join(DATA_DIR, 'patch_state.json')

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
k32.FlushInstructionCache.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t]
k32.FlushInstructionCache.restype = wt.BOOL


class PatchError(RuntimeError):
    pass


def _write_stdout(line):
    """Write one line to stdout if there is a usable one.

    In a PyInstaller --windowed build sys.stdout is None, and older builds did
    `sys.stdout.flush()` unconditionally, which crashed every log() call.
    """
    out = getattr(sys, 'stdout', None)
    if out is None:
        return
    try:
        out.write(line + '\n')
        flush = getattr(out, 'flush', None)
        if flush is not None:
            flush()
    except Exception:
        pass


def log(msg):
    line = '[%s] %s' % (time.strftime('%H:%M:%S'), msg)
    _write_stdout(line)
    try:
        with open(os.path.join(DATA_DIR, 'history.log'), 'a',
                  encoding='utf-8') as f:
            f.write(line + '\n')
    except OSError:
        pass
    return line


class ExchangePatch(object):
    """Locates and toggles the exchange bypass."""

    # offset from the signature hit -> (expected original, replacement, label)
    # filled in dynamically where a byte is data-dependent (the jge offsets)
    def __init__(self):
        self.proc = None
        self.site = 0
        self.rva = 0
        self.patch_ops = []       # [(addr, original, new, label)]
        self.applied = False

    # ------------------------------------------------------------ attach
    def attach(self):
        if self.proc is not None:
            return True
        for pid, exe in SnxProcess.find_pid():
            if 'shipping' not in exe:
                continue
            try:
                self.proc = SnxProcess(pid)
                log('attached pid=%d' % pid)
                return True
            except SnxError as exc:
                log('attach failed: %s' % exc)
        self.proc = None
        return False

    def detach(self):
        if self.proc:
            self.proc.close()
        self.proc = None
        self.applied = False

    def alive(self):
        return self.proc is not None and self.proc.handle is not None

    # ------------------------------------------------------------ locate
    def locate(self):
        """Find the block and build the nine patch operations."""
        if not self.alive():
            raise PatchError('game not attached')
        hits = self.proc.aob_scan(SITE_PATTERN, section='.text')
        if len(hits) != 1:
            raise PatchError('signature matched %d places in .text (need exactly 1)'
                             % len(hits))
        s = hits[0]
        blob = self.proc.read(s, 0xB0)

        ops = []
        # A) three "not enough -> fail" jumps  (7C xx)
        for off in (0x07, 0x0D, 0x13):
            orig = blob[off:off + 2]
            if orig[0] != 0x7C:
                raise PatchError('expected jl at +0x%X, got %s' % (off, orig.hex(' ')))
            ops.append((s + off, orig, NOP2, 'jl+0x%X' % off))
        # B) three charge calls  (E8 rel32 -> the same target)
        targets = set()
        for off in (0x1D, 0x5F, 0x9F):
            orig = blob[off:off + 5]
            if orig[0] != 0xE8:
                raise PatchError('expected call at +0x%X, got %s'
                                 % (off, orig.hex(' ')))
            rel = struct.unpack_from('<i', orig, 1)[0]
            targets.add(s + off + 5 + rel - self.proc.main.base)
            ops.append((s + off, orig, MOV_EAX_0, 'charge+0x%X' % off))
        if len(targets) != 1:
            raise PatchError('charge calls point at different targets: %r'
                             % sorted(targets))
        # C) three "jge ok"  -> "jmp ok"
        for off in (0x2A, 0x6A, 0xAA):
            orig = blob[off:off + 1]
            if orig[0] != 0x7D:
                raise PatchError('expected jge at +0x%X, got %s'
                                 % (off, orig.hex(' ')))
            ops.append((s + off, orig, JMP8, 'jge+0x%X' % off))

        self.site = s
        self.rva = s - self.proc.main.base
        self.patch_ops = ops
        self.charge_rva = targets.pop()
        log('block found: rva=0x%X, charge target=0x%X, %d patch points'
            % (self.rva, self.charge_rva, len(ops)))
        return self.rva

    # ------------------------------------------------------------ state
    def _ops_for_state(self):
        base = self.proc.main.base
        return [{'rva': addr - base, 'orig': orig.hex(), 'new': new.hex(),
                 'label': label} for addr, orig, new, label in self.patch_ops]

    def _save_state(self):
        try:
            with open(STATE, 'w') as f:
                json.dump({'rva': self.rva,
                           'charge_rva': self.charge_rva,
                           'ops': self._ops_for_state(),
                           'pid': self.proc.pid,
                           'when': time.strftime('%Y-%m-%d %H:%M:%S')}, f)
        except OSError as exc:
            log('warning: could not write state file: %s' % exc)

    @staticmethod
    def _load_state():
        try:
            with open(STATE) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _adopt_state(self, st):
        base = self.proc.main.base
        self.rva = st['rva']
        self.site = base + self.rva
        self.charge_rva = st.get('charge_rva', 0)
        self.patch_ops = [(base + o['rva'], bytes.fromhex(o['orig']),
                           bytes.fromhex(o['new']), o.get('label', ''))
                          for o in st.get('ops', [])]

    # ------------------------------------------------------------ enable
    def enable(self):
        if not self.alive() and not self.attach():
            raise PatchError('game is not running')
        if self.applied:
            return True
        self.locate()
        for addr, orig, new, label in self.patch_ops:
            self.proc.write(addr, new)
        k32.FlushInstructionCache(self.proc.handle,
                                  ctypes.c_void_p(self.site), 0xB0)
        bad = self._readback_bad()
        if bad:
            # roll everything back, then complain
            for addr, orig, new, label in self.patch_ops:
                try:
                    self.proc.write(addr, orig)
                except SnxError:
                    pass
            raise PatchError('read-back mismatch at %s' % ', '.join(bad))
        self.applied = True
        self._save_state()
        log('patch ENABLED (%d points)' % len(self.patch_ops))
        return True

    def _readback_bad(self):
        bad = []
        for addr, orig, new, label in self.patch_ops:
            got = self.proc.read(addr, len(new))
            if got != new:
                bad.append('%s(%s!=%s)' % (label, got.hex(' '), new.hex(' ')))
        return bad

    # ------------------------------------------------------------ disable
    def disable(self):
        if not self.alive() and not self.attach():
            raise PatchError('game is not running')
        if not self.patch_ops:
            st = self._load_state()
            if not st:
                raise PatchError('no original bytes recorded; restart the game to clear')
            self._adopt_state(st)
        for addr, orig, new, label in reversed(self.patch_ops):
            self.proc.write(addr, orig)
        k32.FlushInstructionCache(self.proc.handle,
                                  ctypes.c_void_p(self.site), 0xB0)
        self.applied = False
        try:
            os.remove(STATE)
        except OSError:
            pass
        log('patch DISABLED (original bytes restored)')
        return True

    # ------------------------------------------------------------ status
    def status(self):
        if not self.alive() and not self.attach():
            return 'game-not-running'
        try:
            hits = self.proc.aob_scan(SITE_PATTERN, section='.text')
        except SnxError:
            return 'unreadable'
        if len(hits) == 1:
            return 'clean'
        return 'patched-or-unknown'

    # ------------------------------------------------------------ verify
    def adopt(self):
        """Take over a patch applied by an earlier run (state file + proof)."""
        if not self.alive():
            return False
        st = self._load_state()
        if not st:
            return False
        self._adopt_state(st)
        if self._readback_bad():
            return False
        self.applied = True
        return True

    def verify(self, verbose=True):
        out = []
        if not self.alive() and not self.attach():
            raise PatchError('game is not running')
        st = self._load_state()
        if not st:
            raise PatchError('no patch_state.json -> patch was not applied by this tool')
        self._adopt_state(st)
        out.append('block rva=0x%X  charge target=0x%X'
                   % (self.rva, st.get('charge_rva', 0)))
        blob = self.proc.read(self.site, 0xB0)
        orig_blob = bytearray(blob)
        for addr, orig, new, label in self.patch_ops:
            off = addr - self.site
            for i, b in enumerate(orig):
                orig_blob[off + i] = b
        out.append('orig %s' % orig_blob[:0x20].hex(' '))
        out.append('now  %s' % blob[:0x20].hex(' '))
        bad = self._readback_bad()
        for addr, orig, new, label in self.patch_ops:
            out.append('  %-12s @+0x%02X  %s -> %s'
                       % (label, addr - self.site, orig.hex(' '), new.hex(' ')))
        if bad:
            raise PatchError('mismatch at %s' % ', '.join(bad))
        # sanity: the three jge bytes must now be jmp, the calls must be neutral
        if blob[0x2A] != 0xEB or blob[0x6A] != 0xEB or blob[0xAA] != 0xEB:
            raise PatchError('jge->jmp not in place')
        out.append('decoded: 3x jl->nop / 3x call charge->mov eax,0 / 3x jge->jmp')
        out.append('VERIFY OK')
        if verbose:
            for line in out:
                log(line)
        return True


# ---------------------------------------------------------------- CLI
def main(argv):
    cmd = argv[1] if len(argv) > 1 else 'status'
    p = ExchangePatch()
    try:
        if cmd == 'on':
            p.enable()
            print('RESULT: ON  rva=0x%X' % p.rva)
            return 0
        if cmd == 'off':
            p.disable()
            print('RESULT: OFF')
            return 0
        if cmd == 'status':
            print('RESULT: %s' % p.status())
            return 0
        if cmd == 'verify':
            p.verify()
            print('RESULT: VERIFY OK')
            return 0
        if cmd == 'probe':
            p.attach()
            p.locate()
            print('RESULT: located rva=0x%X' % p.rva)
            return 0
        print('usage: snx_exchange.py [on|off|status|verify|probe]')
        return 2
    except (PatchError, SnxError) as exc:
        print('ERROR: %s' % exc)
        return 1
    finally:
        p.detach()


if __name__ == '__main__':
    sys.exit(main(sys.argv))
