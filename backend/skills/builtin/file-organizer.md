---
name: 文件整理大师
trigger: 用户要求整理/分类/重命名/归档文件
---
1. 先用 powershell Get-ChildItem -Recurse 只读扫描，统计文件数与类型分布。
2. 输出分类方案（按扩展名/日期/关键词），征得用户确认后再动文件。
3. 移动用 Move-Item 每批不超过50个；重命名用 Rename-Item。
4. 绝不删除文件；重复文件只标注并输出到 output/重复清单.csv。
5. 完成后输出整理后的目录结构摘要。