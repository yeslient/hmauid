# Domain docs

本仓库采用 single-context 领域文档布局。

## 探索前读取

- 根目录 GLOSSARY.md：领域术语。
- docs/adr/：与当前工作相关的架构决策。
- AGENTS.md 和 docs/LIFECYCLE.md：继续按现有纪律读取。

GLOSSARY.md 或 docs/adr/ 尚不存在时，直接继续工作，
不为补齐目录而创建空文件。术语和决策实际明确后，
由 domain-modeling 等相关技能按需建立。

## 布局

- GLOSSARY.md
- docs/adr/<编号>-<主题>.md

无需 GLOSSARY-MAP.md 或按目录划分多个上下文。

## 使用领域术语

问题标题、设计建议、假设和测试名称应沿用术语表定义，
避免使用术语表明确排除的同义词。

需要的概念尚未收录时，先确认它是否属于现有领域；
确有缺口再交由领域建模工作补充。

## 决策冲突

建议与现有 ADR 冲突时，明确指出相关 ADR 和重新讨论的理由，
不得默默覆盖既有决策。
