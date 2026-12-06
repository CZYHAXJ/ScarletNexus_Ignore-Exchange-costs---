# NOTICE / 第三方致谢

## DhaosCollider — Cheat Engine 表 "Ignore Exchange Costs"

本项目的**定位思路与特征码**来自 FearlessRevolution 论坛用户 **DhaosCollider**
发布的 SCARLET NEXUS Cheat Engine 表（`ScarletNexus-Win64-Shipping.CT`，Edit 6.1，
标注 "support game ver 1.07 ～"）中的 `Ignore Exchange Costs` 一项。

原表相关脚本片段（为说明来源而引用，非本项目分发内容）：

```
{"trace_exchange1", "8BD8443B6424",         1, 1, start, size},
{"trace_exchange2", "7Cxx3B4424",           2, 1, start, size},
{"trace_exchange3", "7Cxx488D5424xx488BCE", 1, 1, start, size},
```

原帖：<https://fearlessrevolution.com/viewtopic.php?f=4&t=16506>

**本项目没有、也不会再分发原始 `.CT` 文件。** 如需原表请前往原帖自行下载。

## 本项目的改动

1. 把三段碎片特征合并成**一条 29 字节长特征**，并要求「全段唯一命中」；
   原表要求的三段命中数（2 / 3 / 2）在新版游戏上已不成立（本机实测 1 / 2 / 1）。
2. 原表只处理判定（且只清零第 1 格所需数量），第 2、3 格仍会拦。
   本项目在判定之外，额外把该段里的三次 `call 0xED4500` 中置为 `mov eax,0`、
   并把三处 `jge` 改成 `jmp`。
   **注意**：反汇编确认 `0xED4500` 只读 itemId、不写库存，因此「完全不扣材料」
   **并未实现**；实测结论见 [CHANGELOG](CHANGELOG.md)。
3. 用纯 Python（ctypes）重新实现为独立程序，不依赖 Cheat Engine。
