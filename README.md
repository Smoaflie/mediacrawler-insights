# xhs-ADHD Processing Toolkit

本项目基于开源爬虫 **MediaCrawler** 生成的 MySQL 数据库（默认库名 `media_crawler`，核心表 `xhs_note` / `xhs_note_comment`），对数据做二次加工：LLM 分析、短语聚类、原子标签、评论/用户处理以及情感需求报表。

## 功能亮点
- 笔记分析：汇总热门评论与笔记内容，调用 LLM 生成结构化 `analysis_json` 并落库。
- 短语聚类：对分析结果短语做 Embedding + HDBSCAN 聚类，并用 LLM 命名聚类主题。
- 原子标签：基于聚类写入 `atomic_tags_json`、`rich_topics_json` 等字段，补充角色/意图/情绪。
- 用户/评论：多线程抓取用户画像；评论分类共用“相同内容→同标签”的缓存。
- 情感需求管线：抽样子集、微型聚类、二级分类，Flask 报表实时读取数据库。

## 预备条件
- Python 3.10+，MySQL 中已导入 MediaCrawler 数据。
- 可用的 LLM / Embedding 接口（OpenAI 兼容）。
- `.env` 提供数据库与 API 凭证；缺省表/库名可在 `config.py` 覆盖。

## 快速开始
```bash
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env   # 填写 MYSQL/LLM/Embedding 等变量
```
常用字段：`MYSQL_HOST`/`MYSQL_USER`/`MYSQL_PASSWORD`/`MYSQL_DATABASE`、`LLM_API_KEY`、`LLM_ANALYSE_API_KEY`、`EMBEDDING_API_KEY`。脚本会在 `xhs_note`/`xhs_note_comment` 自动补充分析/标签相关列。

## 主流程（main.py）
| 模式 | 作用 |
| --- | --- |
| `process_notes` | 生成或更新 `analysis_json`（仅处理 NULL 行），会拉取评论汇总给 LLM。 |
| `cluster_phrases` | 读取 `analysis_json` 短语做向量化 + HDBSCAN 聚类 + LLM 命名，结果缓存于 `tmp/`。 |
| `atomic_tags` | 结合聚类结果写入原子标签、角色、意图、情绪及 `rich_topics_json`。 |

示例：
```bash
python main.py --mode process_notes
python main.py --mode cluster_phrases
python main.py --mode atomic_tags
```

## 情感需求流程
```bash
python emotional_pipeline.py --step subset         # 构建/保存子集
python emotional_pipeline.py --step micro          # 抽样 + 微型探索
python emotional_pipeline.py --step micro_cluster  # 对微探索短语聚类并命名
python emotional_pipeline.py --step classify       # 使用微聚类标签做 L2 分类
python emotional_pipeline.py --step report         # 启动 Flask 报表 http://0.0.0.0:5050
python emotional_pipeline.py --step all            # 依次执行 subset/micro/micro_cluster/classify
```
- `micro_cluster` 读取 `tmp/emotional_micro_samples.jsonl`，聚类后写入 `tmp/emotional_micro_cluster_labels.json`。
- `classify` 优先使用微聚类标签，缺失时回退 `emotional_config.py` 的人工列表；LLM 返回 JSON（含 `rich_topics`）并自动入库 `emotional_need_label` 等。
- `report` 实时读取数据库，不再生成静态 HTML；页面支持按逗号分隔标签筛选并展示微聚类概览。

## 其他脚本
- `fetch_user_info.py --workers 6 --sleep 1` 并发抓取用户画像，跳过已入库 `user_id`。
- `comment_classifier.py --batch-size 200 --threads 6` 评论分类，缓存“内容→标签”映射后批量更新。
- `cluster_pipeline.py` / `processor.py` / `atomic_processor.py`：三阶段主流程实现。
- `embedding_client.py` / `phrase_clusterer.py`：向量化、聚类与命名的可复用组件。
- `tmp/`：缓存子集、Embedding、聚类结果及微型探索输出。

## 使用提示
- `--step all` 仅跑离线环节，查看报表需另启 `--step report`。
- 运行前确认 LLM/Embedding/抓取接口可用，必要时在 `.env` 中配置代理与 API Key。
- 数据库默认使用 `media_crawler`，可在 `.env` 或 `config.py` 调整；脚本会自动创建所需分析/标签列。
