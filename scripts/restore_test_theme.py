"""恢复测试主题的关键词配置（P0 测试数据恢复脚本）"""
import json
from pathlib import Path

keywords_file = Path(__file__).parent.parent / "backend" / "db" / "custom_libraries" / "theme_keywords.json"

with open(keywords_file, "r", encoding="utf-8") as f:
    data = json.load(f)

if "测试主题" not in data:
    data["测试主题"] = ["test"]
    with open(keywords_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("✅ 已恢复'测试主题'关键词配置")
else:
    print("✅ '测试主题'关键词配置已存在，无需恢复")

# 验证
with open(keywords_file, "r", encoding="utf-8") as f:
    data2 = json.load(f)
print(f"当前关键词文件共 {len(data2)} 个主题")
print(f"测试主题关键词: {data2.get('测试主题', 'NOT FOUND')}")
