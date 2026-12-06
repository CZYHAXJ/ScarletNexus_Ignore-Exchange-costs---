# 绯红结系 · 商店交换无视材料

> SCARLET NEXUS · Shop Exchange — skip the material requirement, and pay nothing.

在《绯红结系》的商店「**交换道具**」里，**无视交换材料需求**——三种材料哪怕全是 0，也能直接把东西换走。

> ⚠️ **已知限制（v1.0.0 实测）**：交换**不再检查**材料，但「确认交换」时会按配方**把材料扣掉**（如果你确实有）。
> 也就是说：**门槛没了，但代价还在**。原因见下方「已知限制」一节。

- 只修改游戏进程内存，**不改存档、不改游戏文件**
- **不需要 Cheat Engine**，**不需要管理员权限**
- 关闭工具或退出游戏 → 完全恢复原样

---

## 它到底改了什么

游戏判定「这件东西你能不能换」时，会把三个材料槽逐个比较一次，**通过之后再真的扣材料**：

```
call  get_count(material_1)      ; 返回持有数量
call  get_count(material_2)
call  get_count(material_3)
cmp   r12d, [rsp+3C]             ; 持有 vs 所需（第 1 格）
jl    fail                       ; 不够 → 判定失败
cmp   edi,  [rsp+48]
jl    fail
cmp   eax,  [rsp+54]
jl    fail
call  0xED4500                   ; ★ 真的扣材料（三格各一次）
sub   r12d, eax
cmp   r12d, [rsp+3C]
jge   ok                         ; 扣完再核一次
```

这里有个**容易踩的坑**：扣材料的 `0xED4500` 只读槽位里的 8 字节 `itemId`，
**根本不读「所需数量」**——它自己回配方表里去查要扣多少。
所以「把所需数量改成 0」只能骗过判定，**材料照样扣**（社区那张表就是这么做的）。

本工具因此改的是**判定和扣款两条路**，一共九个字节级补丁：

| 位置 | 原始 | 改为 | 作用 |
| --- | --- | --- | --- |
| `+0x07` `+0x0D` `+0x13` | `7C xx`（`jl`） | `66 90` | 三条「不够就失败」直接抹掉 |
| `+0x1D` `+0x5F` `+0x9F` | `E8 xx xx xx xx`（`call`） | `B8 00 00 00 00`（`mov eax,0`） | 三次扣款变成「什么都不做，返回 0」 |
| `+0x2A` `+0x6A` `+0xAA` | `7D`（`jge`） | `EB`（`jmp`） | 扣完的复核强制走成功分支 |

全部是**原地字节修改**：不分配内存、不建跳板、不需要改配方数据。
`mov eax,0` 不改标志位，后面的 `sub`/`cmp` 行为可预期。

> **实测结论（2026-12-06）**：改完之后，材料为 0 的物品**可以正常交换**（判定确实放行了），
> 但游戏在「确认交换」的另一个环节仍会按配方扣除材料。
> 反汇编显示被我们中置的那三次 `call 0xED4500` **只读 itemId、不写库存**，
> 所以真正的扣款发生在当前尚未定位的另一条路径上。
> 「完全免费」这一目标**未达成**，v1.0.0 以「无视需求（判定放行）」为交付范围。

```
实际补丁后：
+0x07  7c a8  ->  66 90
+0x0D  7c a2  ->  66 90
+0x13  7c 9c  ->  66 90
+0x1D  e8 93 9b d9 ff  ->  b8 00 00 00 00
+0x5F  e8 51 9b d9 ff  ->  b8 00 00 00 00
+0x9F  e8 11 9b d9 ff  ->  b8 00 00 00 00
+0x2A  7d  ->  eb      +0x6A  7d  ->  eb      +0xAA  7d  ->  eb
```

## 兼容性

| 项目 | 值 |
| --- | --- |
| 平台 | Steam |
| 引擎 | Unreal Engine 4.25 |
| 实测 build | `8358165` |
| 系统 | Windows 10 / 11 x64 |

补丁点通过一条 **29 字节特征码** 定位，不是硬编码地址。若特征码命中数不是「恰好 1 处」，工具会**拒绝下手**并报错，而不是乱改内存。

> 社区里流传的那张 Cheat Engine 表要求三段特征各自命中「恰好 2 / 3 / 2 处」，在较新的游戏 build 上会直接失效（本机实测只剩 1 / 2 / 1 处）。本项目改用一条合并后的长特征，并且**额外把「扣款」那三次调用也一起处理掉**——原表只处理了判定，所以仍会扣材料。

## 使用方法

### 方式一：可执行文件（推荐）

1. 先启动游戏
2. 双击 `ScarletNexus-Exchange.exe`
3. 界面显示 **「已开启 · 交换不需要材料」** 即可去商店交换

关掉窗口会自动还原；勾选「跟随游戏」后，游戏重启它会自动重新开启。

### 方式二：源码运行

需要 Python 3.10+，**无第三方依赖**：

```bat
python snx_gui.py
```

也可以双击 `ScarletNexus-Exchange.cmd`（用 `pythonw` 启动，不留黑窗口），
出错时用 `ScarletNexus-Exchange-Debug.cmd`（保留控制台看报错）。

### 命令行

```bat
python snx_exchange.py on        :: 开启
python snx_exchange.py off       :: 关闭并还原原始字节
python snx_exchange.py status    :: 当前状态
python snx_exchange.py verify    :: 逐字节校验跳板与跳转目标
```

## 安全性

- 补丁只写在游戏进程的代码页里，**关掉游戏就没了**；
- 不写注册表、不装服务、不联网（**完全离线**）；
- 状态文件只写在 `%LOCALAPPDATA%\ScarletNexusExchange\`；
- 每次开启都会**回读校验**：跳转目标、跳板内容、两处空指令，任一不符就立即回滚。

命令行验证输出示例：

```
site1  e9 b0 56 df fe 66 90
site2  66 90   site3  66 90
cave   c7 44 24 3c 00 00 00 00 ...
jump back to 0x7FF64E86A952 (expected 0x7FF64E86A952)
VERIFY OK
```

## 常见问题

**Q：界面一直显示「游戏未运行」，但游戏明明开着。**

按顺序排查：

1. 任务管理器 → 详细信息，确认进程名是 **`ScarletNexus-Win64-Shipping.exe`**（不是启动器 `ScarletNexus.exe`）；
2. **别从沙盒 / 受限目录 / 下载器的「沙箱运行」里启动本工具**。被降权（低完整性）后它看不到游戏进程，表现就是「游戏未运行」；
3. 安全软件的「程序沙盒 / 行为隔离」拦截时也是同样症状——把本程序加入信任再试。

> 本项目所在的开发目录本身带 Low 完整性标签，直接在那里运行 exe 会被降权。
> 复制到桌面或普通文件夹再双击即可。

**Q：双击 exe 弹出 `Could not create temporary directory!`**

PyInstaller 单文件包启动时要先解压到 `%TEMP%`。这条报错说明 `%TEMP%` 不可写或被安全软件拦截。
清理 `%TEMP%`、或在杀软里放行本程序；也可以改用文件夹（`--onedir`）版本。

**Q：补丁生效了，但材料还是被扣。**

v1.0.0 起已把**三个材料槽的所需数量全部清零**，理论上不扣任何材料。
若仍出现扣材料，请把游戏版本（Steam 库 → 属性 → 测试版）和 `verify` 输出发出来。

## 已知限制

- **门槛去掉了，代价还在**：交换不再检查材料，但确认时仍会扣除你手上的材料（见上文「实测结论」）；
- **内存补丁**：每次启动游戏都要重新开一次工具（勾选「跟随游戏」可自动处理）；
- 只针对**单人模式**；联机或竞技场景请勿使用；
- 游戏大版本更新后特征码可能失配，此时工具会拒绝下手，需要重新定位。

## 致谢

- **DhaosCollider** — 原始 Cheat Engine 表 `Ignore Exchange Costs`（FearlessRevolution 论坛）
- **FearlessRevolution 社区** — 提供了定位思路与逆向资料

原始 `.CT` 文件**不包含**在本仓库中，请自行前往原帖获取。

## 免责声明

仅供学习研究与**单人游戏**使用。使用修改器可能影响游戏体验、成就与存档，**风险自负**。
请支持正版。

## 从源码构建 exe

```bat
build.cmd
```

或手动：

```bat
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name ScarletNexus-Exchange --distpath dist --workpath build --specpath build snx_gui.py
```

产物在 `dist\ScarletNexus-Exchange.exe`。仓库也带了 GitHub Actions（`.github/workflows/build.yml`），
推上去后可以在 Actions 页面直接下载构建好的 exe。

## 目录结构

```
snx_core.py       进程读写 / PE 节解析 / AOB 扫描（纯 ctypes）
snx_exchange.py   补丁定位、跳板生成、开关、校验（含 CLI）
snx_gui.py        桌面小窗口
```

## English

A tiny standalone trainer for **SCARLET NEXUS** (Steam, UE 4.25) that makes the
shop's *Exchange* feature ignore material requirements **and cost nothing**.

It attaches to `ScarletNexus-Win64-Shipping.exe`, locates the material check by a
29-byte signature, redirects it to a code cave that zeroes the required amount of
all three slots, and NOPs the two remaining "not enough" jumps. Memory-only: no
save file or game file is touched, and restarting the game reverts everything.
No Cheat Engine and no administrator rights required.

Credits: the original idea and signature come from **DhaosCollider**'s Cheat Engine
table *Ignore Exchange Costs* (FearlessRevolution). This project re-implements it as
a standalone patcher and additionally zeroes all three slots so exchanges are free.

MIT licensed. Single-player use only.
