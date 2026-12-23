# 参数化出图脚本

脚本适用于单根单层圆形立绕、两脚端面轴向错位、主视左右分开且两脚同向平直的线圈。模板采用横向 A3、第三角法及三视图 2:1。一组规格一页。尺寸跨度明显变化时复核投影和标注是否仍放得下，必要时调整三视图比例与版面。

## 运行

需要 Python 3.10+、numpy、Pillow 和 reportlab。

```powershell
python "<技能目录>/scripts/draw_edgewound_coils.py" "<项目目录>/coil-parameters.json" --output "<项目目录>/output/pdf"
# 可选：指定或清空页脚密级行
python "<技能目录>/scripts/draw_edgewound_coils.py" "<项目目录>/coil-parameters.json" --output "<项目目录>/output/pdf" --footer ""
```

脚本从本技能 assets 目录读取谱磁 Logo。默认使用 Windows Fonts 的 simhei.ttf、arial.ttf 和 arialbd.ttf。可用 --font-dir 指向包含这三个字体文件的目录。

## 参数

以 [example.json](example.json) 为起点，将修改后的参数保存在项目中。revision 和 date 分别为版次与 YYYY-MM-DD 日期。source_note 可简述图样来源。shared 提供同批规格通用项，coils 中每条记录覆盖通用项。

| 字段 | 含义 |
| --- | --- |
| number, turns | 项目的 PMT 图号及绕制匝数 |
| bore, od | 名义内孔与外径，单位 mm |
| thickness, width | 铜厚（轴向）与扁线宽（径向），单位 mm |
| lead_center_distance | 主视两脚横向中心距，单位 mm |
| projection, solder_length | 从本体外圆下切线算的脚长及从脚端量的焊锡长度，单位 mm |
| winding_factor | 用户同意的轴向占用系数 |
| minimum_height, maximum_height | 可选的成品轴向总厚下限、上限，单位 mm。省略 maximum_height 时按匝数乘单匝轴向占用 |
| maximum_height_strict | 可选。true 表示轴向上限用严格小于，默认用小于等于 |
| minimum_bore, maximum_od | 可选。成品内孔严格下限、外径严格上限，单位 mm |
| exit_angle | 可选。试制出线过渡的几何参数，默认 42° |
| footer | 可选。页脚密级文字（如 `CONFIDENTIAL` 或「内部资料」）。省略或空字符串时不画这一行；命令行 `--footer "文字"` 可覆盖 JSON 中的设置 |

模型按名义尺寸绘制。脚形和出线过渡根据样件核对。用户未采用系数口径时，应改用该项目给定的节距和验收逻辑。超过名义几何可容纳的限制时先核对数据。模板在轴向实体总高与该配置的验收值矛盾时会报错。

## 示例预期

两份示例均为 1.0 × 8.0 mm、Ø20 / Ø36 mm、主视脚中心距 15 mm、每脚伸出 6 mm、焊锡长度 5 mm。取单匝轴向占用 1.2 mm，5 匝总厚上限 6.0 mm、轴向脚距 4.8 mm，12 匝分别为 14.4 mm 与 13.2 mm。
