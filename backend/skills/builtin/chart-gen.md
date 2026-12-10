---
name: 图表生成器
trigger: 用户要求画图/可视化/图表
---
1. matplotlib 绘图，保存到 output/ 目录，dpi=150。
2. 中文字体：plt.rcParams['font.sans-serif']=['Microsoft YaHei']; plt.rcParams['axes.unicode_minus']=False。
3. 柱状图比较类别、折线看趋势、饼图看占比(不超过6块)、散点看相关性。
4. 标题/轴标签/图例齐全；数据从工作空间内文件读取。
5. 保存后打印文件绝对路径。