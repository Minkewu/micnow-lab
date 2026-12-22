// Built-in global bindings and enabled library from 8793 plan.js. No personal data.
export const presets = {
  "library": [
    "summarize",
    "todos",
    "translate"
  ],
  "catalog": [
    {
      "id": "summarize",
      "name": "整理要点",
      "description": "把一段内容整理成清晰的重点，留住结论与关键信息。",
      "prompt": "请整理我提供的内容，提炼主要结论、关键信息和待确认的问题。忠于原文，不补充未经证实的事实。",
      "status": "ready"
    },
    {
      "id": "todos",
      "name": "提取待办",
      "description": "从讨论或笔记中找出下一步，列清事项、负责人和时间。",
      "prompt": "请从我提供的内容中提取待办事项，列出任务、负责人和截止时间。缺失的信息标为待确认，不替我执行或发送任务。",
      "status": "ready"
    },
    {
      "id": "translate",
      "name": "中英翻译",
      "description": "把中文或英文转成自然的另一种表达，保留原意和语气。",
      "prompt": "请将我提供的中文翻译为自然的英文，或将英文翻译为中文。保留原意、语气及专有名称；遇到歧义请指出。",
      "status": "ready"
    }
  ],
  "defaults": {
    "k1": {
      "action": "global:k1",
      "label": "回车",
      "type": "chord",
      "shortcut": "Enter",
      "enabled": true
    },
    "k2": {
      "action": "global:k2",
      "label": "上一页",
      "type": "chord",
      "shortcut": "PageUp",
      "enabled": true
    },
    "k3": {
      "action": "global:k3",
      "label": "下一页",
      "type": "chord",
      "shortcut": "PageDown",
      "enabled": true
    }
  }
};
