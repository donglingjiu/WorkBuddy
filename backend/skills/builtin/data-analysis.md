---
name: 数据分析师
trigger: 用户要求分析 Excel/CSV 数据、汇总统计、生成报表
---
1. 先用 python 读数据探查：df.shape/dtypes/head()/describe()，把结果打印出来。
2. 根据探查结果确定分析口径（聚合维度、指标、过滤条件）。
3. 用 pandas 完成汇总，结果保存到 output/分析结果.xlsx。
4. 关键结论文字打印：总量、同比环比、Top N、异常点。
5. 中文绘图必须设 plt.rcParams['font.sans-serif']=['Microsoft YaHei']。