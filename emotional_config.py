from __future__ import annotations


# Paths
PATH_SUBSET_OUTPUT = "tmp/emotional_subset.json"
PATH_MICRO_OUTPUT = "tmp/emotional_micro_samples.jsonl"
PATH_REPORT_OUTPUT = "reports/emotional_needs_report.html"
PATH_MICRO_CLUSTER_LABELS = "tmp/emotional_micro_cluster_labels.json"

# Micro exploration
EXPLORATION_SAMPLE_SIZE = 1000
EXPLORATION_PROMPT = '''
你是一个深度心理分析师,请分析以下每一条评论:

如果这条评论与“情感与理解需求”无关，请只返回 {{"relevant": false}}。

如果这条评论相关，请你用1到4个精炼的短语，总结它所表达的所有“具体的感想或需求”。

【输出格式】

JSON

{{
  "relevant": true,
  "specific_needs_list": [
    "...",
    "..."
  ]
}}

【示例1】

输入评论： “我也是，好痛苦，没人懂我”

你的输出： {{"relevant": true, "specific_needs_list": ["寻求对痛苦的共鸣", "缓解孤独感"]}}

【示例2】

输入评论： “我妈总说我懒，根本不是这样的”

你的输出： {{"relevant": true, "specific_needs_list": ["渴望家人的接纳与认可", "不想被误解"]}}

【示例3】

输入评论： “专注达这个药效果怎么样？”

你的输出： {{"relevant": false, "specific_needs_list": []}}

【正式任务】

{content}
'''

L2_TOPIC = ["认知与执行功能","情感与自我认知","社交与人际关系","诊断与干预","学习与教育"]
L2_PROMPT_TEMPLATE = """
你是一个严格的数据分类助手。你的任务是分析帖子，并严格按照JSON对象格式返回结果。

【输出格式】

JSON

["...", "...", ]

从下方的**【标签列表】**中，选出 1 到 5 个最相关的标签。

【标签列表】 

{labels_list}

【正式任务】

{content}
"""

# Subset selection
SUBSET_COMMENT_TYPES = ["Substantive"]


# Emotional category taxonomy
EMOTIONAL_CATEGORY_TREE = {
    "认知与执行功能": {
        "title": "🧠 认知与执行功能 (Cognition & Executive Function)",
        "labels": [
            "专注力 (Attention)",
            "记忆力 (Memory)",
            "拖延 (Procrastination)",
            "任务启动 (Task Initiation)",
            "任务执行 (Task Execution)",
            "任务分解 (Task Decomposition)",
            "时间管理 (Time Management)",
            "冲动控制 (Impulse Control)",
            "信息处理 (Information Processing)",
            "信息过载 (Information Overload)",
            "思维模式 (Thinking Patterns)",
            "思维跳跃 (Racing/Jumping Thoughts)",
            "思维整理 (Thought Organization)",
        ],
    },
    "情感与自我认知": {
        "title": "❤️ 情感与自我认知 (Emotion & Self-Perception)",
        "labels": [
            "自我认知 (Self-Perception)",
            "自我认同 (Self-Identity)",
            "自我接纳 (Self-Acceptance)",
            "自我价值 (Self-Worth)",
            "自我怀疑 (Self-Doubt)",
            "自我批评 (Self-Criticism)",
            "成就感 (Sense of Achievement)",
            "情绪管理 (Emotional Regulation)",
            "情绪表达 (Emotional Expression)",
            "压力感知 (Stress Perception)",
            "焦虑感 (Anxiety)",
            "挫败感 (Frustration)",
            "矛盾心理 (Ambivalence)",
            "过往反思 (Reflection on Past)",
        ],
    },
    "社交与人际关系": {
        "title": "🫂 社交与人际关系 (Social & Interpersonal)",
        "labels": [
            "寻求理解 (Need for Understanding)",
            "寻求共鸣 (Need for Empathy)",
            "寻求接纳 (Need for Acceptance)",
            "寻求肯定 (Need for Validation)",
            "寻求归属感 (Need for Belonging)",
            "寻求支持 (Need for Support)",
            "反感标签化 (Aversion to Labeling)",
            "反感刻板印象 (Aversion to Stereotypes)",
            "社交孤独感 (Social Loneliness)",
            "人际误解 (Interpersonal Misunderstanding)",
            "家庭关系 (Family Relationships)",
            "有效沟通 (Effective Communication)",
        ],
    },
    "诊断与干预": {
        "title": "🩺 诊断与干预 (Diagnosis & Intervention)",
        "labels": [
            "诊断过程 (Diagnosis Process)",
            "诊断焦虑 (Diagnosis Anxiety)",
            "诊断确认 (Diagnosis Confirmation)",
            "诊断后感受 (Post-Diagnosis Feelings)",
            "药物治疗 (Medication Treatment)",
            "药物副作用 (Medication Side Effects)",
            "药物效果 (Medication Efficacy)",
            "治疗方案 (Treatment Plans)",
            "干预效果 (Intervention Effectiveness)",
            "症状管理 (Symptom Management)",
        ],
    },
    "学习与教育": {
        "title": "🏫 学习与教育 (Learning & Education)",
        "labels": [
            "学习困难 (Learning Difficulties)",
            "学习焦虑 (Learning Anxiety)",
            "学业压力 (Academic Pressure)",
            "教育体系 (Education System)",
            "阅读困难 (Reading Difficulties)",
            "阅读偏好 (Reading Preferences)",
            "学习方法 (Study Methods)",
            "学习环境 (Learning Environment)",
            "结构化学习 (Structured Learning)",
            "个性化教育 (Personalized Education)",
            "教师支持 (Teacher Support)",
        ],
    },
    "育儿与家庭": {
        "title": "👨‍👩‍👧 育儿与家庭 (Parenting & Family)",
        "labels": [
            "育儿策略 (Parenting Strategies)",
            "育儿焦虑 (Parenting Anxiety)",
            "育儿支持 (Parenting Support)",
            "孩子学业 (Child's Academics)",
            "孩子情绪 (Child's Emotional Health)",
            "孩子兴趣 (Child's Interests)",
            "理解孩子 (Understanding the Child)",
            "儿童教育 (Child Education)",
        ],
    },
    "生活与健康": {
        "title": "🌿 生活与健康 (Life & Well-being)",
        "labels": [
            "职业规划 (Career Planning)",
            "经济担忧 (Economic Anxiety)",
            "饮食健康 (Diet and Health)",
            "进食问题 (Eating Issues)",
            "睡眠质量 (Sleep Quality)",
            "失眠 (Insomnia)",
            "运动健康 (Exercise and Health)",
            "身体协调 (Motor Skills)",
            "感官体验 (Sensory Experience)",
            "生活规律 (Routine)",
            "家务管理 (Household Chores)",
            "收纳整理 (Organization/Tidiness)",
            "内容偏好 (Content Preferences)",
            "探索新知 (Knowledge Exploration)",
            "生育观念 (Views on Childbearing)",
        ],
    },
    "特质与认知": {
        "title": "💡 特质与认知 (Traits & Awareness)",
        "labels": [
            "ADHD 认知 (ADHD Awareness)",
            "ADHD 成因 (ADHD Etiology)",
            "ADHD 症状 (ADHD Symptoms)",
            "ADHD 管理 (ADHD Management)",
            "ADHD 症状区分 (Symptom Differentiation)",
            "多动 (Hyperactivity)",
            "天赋与潜能 (Talent & Potential)",
            "创造力 (Creativity)",
        ],
    },
}

MAJOR_CATEGORY_OVERVIEW = "\n".join(EMOTIONAL_CATEGORY_TREE.keys())

MAJOR_CATEGORY_PROMPT_TEMPLATE = """
你是一名严格的数据分析师，你的任务是分析帖子，并严格按照JSON对象格式返回结果。

【输出格式】
JSON

{{
  "atomic_tags": {{
    "user_role": "...",
    "intent": "...",
    "emotion": "..."
  }},
  "main_topics": [
    "...",
    "..."
  ]
}}
【任务1：atomic_tags（原子标签）】 请你依次“思考”并“强制”为以下原子维度做出单项选择：

user_role (用户角色): 帖子是否清晰透露了作者身份（如：患者、家长）？

选择： ["患者本人", "家长", "伴侣/朋友", "观察者", "Unknown"] (信息不足时必须选 Unknown)

intent (发帖意图): 帖子的主要目的是什么？

选择： ["寻求建议", "分享经验", "宣泄情绪", "提供资源", "其他", "Unknown"]

emotion (主要情绪): 帖子是否带有强烈情绪？

选择： ["Anxiety", "Sadness", "Anger", "Positive", "Neutral", "Unknown"]

【任务2：main_topics（主题）】

从下方的**【主题列表】**中，选出 1 到 3 个最相关的标签。

如果均不相关，返回 [] (空列表)。

【主题列表】
{category_overview}

【文本】
{content}
"""


# Report settings
REPORT_DEFAULT_PAGE_SIZE = 20
REPORT_MAX_ROWS = 5000