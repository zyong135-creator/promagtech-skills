# 谱磁科技 · 磁性元件工程技能（公开版）

**SHENZHEN PROMAGTECH CO., LTD.** · [www.promagtech.com](https://www.promagtech.com)

把磁性元件开发图、扁线立绕线圈图、电性能测试报告的出图与编制方法，写成 AI 编程助手（Codex / WorkBuddy）可以直接调用的技能：一份 `SKILL.md` 说明流程与判断规则，配可运行的 Python 脚本。

> 本仓库是**脱敏公开版**：只保留通用方法、版式规则与参数化脚本，不含任何真实产品的图纸、设计参数、客户信息及成本/报价口径。含内部内容的完整版仅在谱磁科技内部使用。

## 包含的技能

| 技能 | 用途 | 内容 |
|---|---|---|
| `promagtech-development-drawing` | 生成或修订单页 A3 磁性元件开发工程图：三视图、结构与剖面、磁芯及零件尺寸、绕组原理图、性能参数表、标题栏 | `SKILL.md`、`references/drawing-rules.md`（投影、尺寸、绕组、数值复核规则）、`scripts/check_drawing.py`（PDF 基础交付检查）、`assets/promagtech_logo.png`、`agents/openai.yaml` |
| `promagtech-edgewound-coil-drawing` | 生成或修订圆形扁铜线立绕（edgewound）线圈开发图：三视图 + 3D、脚距与焊锡标注、端视遮挡 | `SKILL.md`、`references/renderer.md`（脚本参数说明）、`references/core-mounted-round-windings.md`（带磁芯/底板装配画法）、`references/example.json`（示意参数）、`scripts/draw_edgewound_coils.py`（参数化出图，一个规格一张横向 A3 PDF） |
| `promagtech-electrical-test-report` | 编制电感电性能测试报告：初始电感 L0、直流叠加、DCR、耐压，逐件数据与曲线 | `SKILL.md`、`scripts/read_dpg10.py`（DPG10 测试仪 PDF 导出 → JSON）、`assets/promagtech-logo.png` |

## 安装

```bash
git clone https://github.com/zyong135-creator/promagtech-skills.git
```

- **Codex**：把三个技能目录复制到 `~/.codex/skills/`（Windows：`%USERPROFILE%\.codex\skills\`）。
- **WorkBuddy**：复制到 `~/.workbuddy/skills/`。
- 用法示例：在对话里写 `使用 $promagtech-edgewound-coil-drawing，按 coil-parameters.json 出图`。

## 运行环境

- Python 3.10+
- 绘图脚本：`numpy`、`pillow`、`reportlab`
- 检查/解析脚本：`pypdf`
- 字体默认读取 Windows `Fonts` 目录的 `simhei.ttf`（中文）、`arial.ttf`、`arialbd.ttf`；其他系统可用 `--font-dir` 指定目录，或改脚本中的字体名。

```bash
# 1) 用示意参数出两张立绕线圈图
python promagtech-edgewound-coil-drawing/scripts/draw_edgewound_coils.py \
  promagtech-edgewound-coil-drawing/references/example.json --output out

# 2) 做基础交付检查（单页、A3 幅面、品牌字样、缺字、Logo 位图）
python promagtech-development-drawing/scripts/check_drawing.py out/PMT-EWC-DEMO-05T_A3.pdf

# 3) 需要页脚密级行时（默认留空）
python promagtech-edgewound-coil-drawing/scripts/draw_edgewound_coils.py \
  promagtech-edgewound-coil-drawing/references/example.json --output out --footer "CONFIDENTIAL"
```

## 使用边界

- 技能中的公式、规则和检查清单用于辅助工程判断，**不替代**设计核算、样件实测、工艺评审与放行签核。
- `references/example.json` 的尺寸与图号（`PMT-EWC-DEMO-*`）仅为演示版式与脚本用，不是任何真实产品规格。
- `check_drawing.py` 只做版式类基础检查，不判断尺寸对错、磁路或电气性能；基础检查通过 ≠ 工程验证通过。

## 许可

代码与文档采用 [MIT License](LICENSE)。谱磁科技 LOGO、「谱磁」「PROMAGTECH」字样与商标归深圳市谱磁科技有限公司所有，仅用于按本技能生成的公司文档。

## 联系

深圳市谱磁科技有限公司 · SHENZHEN PROMAGTECH CO., LTD.
www.promagtech.com · zyong@promagtech.cn · +86 132 6706 9281
