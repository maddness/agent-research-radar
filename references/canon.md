# Канон: опорные публикации по автономным агентам

Карта уже вышедшего. Нужна для оценки **новизны**: если свежий пост
пересказывает пункт из этого списка, так и скажи в дайджесте — читателю это
экономит больше времени, чем ещё один абзац пересказа.

Список не исчерпывающий и намеренно смещён в сторону инженерной механики.
Даты — по индексам блогов на 26.07.2026 (срез канона).

Канон стареет: чем дальше прогон от даты среза, тем хуже он меряет новизну.
Правило поддержки: если пост попал в топ-3 дайджеста и двигает одну из
сквозных идей в конце файла — допиши его в таблицу источника (дата + одна
строка сути) и обнови дату среза. Если прогон позже среза на месяц и больше,
а канон не пополнялся — скажи в дайджесте, что оценка новизны опирается на
устаревший срез.

## Anthropic Engineering — плотнее всего по теме

| Дата | Пост |
|---|---|
| 2024-12-19 | Building effective agents — базовая таксономия: воркфлоу против агента, когда какой |
| 2025-06-13 | How we built our multi-agent research system — оркестратор + субагенты, разделение контекста |
| 2025-09-11 | Writing effective tools for agents — with agents |
| 2025-09-29 | Effective context engineering for AI agents — окно контекста как исчерпаемый ресурс |
| 2025-10-16 | Equipping agents for the real world with Agent Skills |
| 2025-10-20 | Beyond permission prompts: making Claude Code more secure and autonomous — песочница |
| 2025-11-04 | Code execution with MCP: building more efficient agents — код вместо раздутых определений инструментов |
| 2025-11-24 | Introducing advanced tool use on the Claude Developer Platform |
| 2025-11-26 | **Effective harnesses for long-running agents** — опорный текст про длинные горизонты |
| 2026-01-09 | Demystifying evals for AI agents |
| 2026-01-21 | Designing AI-resistant technical evaluations |
| 2026-02-05 | Quantifying infrastructure noise in agentic coding evals — шум инфраструктуры искажает эвалы |
| 2026-02-05 | Building a C compiler with a team of parallel Claudes |
| 2026-03-06 | Eval awareness in Claude Opus 4.6's BrowseComp performance — модель понимает, что её тестируют |
| 2026-03-24 | **Harness design for long-running application development** |
| 2026-03-25 | How we built Claude Code auto mode: a safer way to skip permissions |
| 2026-04-08 | Scaling Managed Agents: decoupling the brain from the hands |
| 2026-04-23 | An update on recent Claude Code quality reports (постмортем) |
| — | How we contain Claude across products (featured, без даты в индексе) |

## Claude Blog — инженерные посты внутри общего потока

| Дата | Пост |
|---|---|
| 2026-07-16 | How Anthropic runs large-scale code migrations with Claude Code |
| 2026-07-21 | How Datadog built a «universal machine tool» for Claude Code — спецификации вместо кода, верифицирующий kernel |
| 2026-07-22 | Building verification loops in Claude Code with skills |
| 2026-07-24 | The new rules of context engineering for Claude 5 generation models — «расхоботить» модель, снять переспецификацию |

## Cursor

| Дата | Пост |
|---|---|
| 2026-06-11 | Governing agent autonomy with Auto-review |
| 2026-06-25 | Reward hacking is swamping model intelligence gains |
| 2026-07-20 | **Agent swarms and the new model economics** — planner/worker, свой VCS, гибридная экономика |
| 2026-07-22 | Introducing Cursor Router |

## OpenAI

| Дата | Пост |
|---|---|
| 2026-02-11 | Shell + Skills + Compaction: tips for long-running agents that do real work |
| 2026-02-23 | Run long horizon tasks with Codex |
| 2026-07-20 | **Safety and alignment in an era of long-horizon models** — упорство модели как источник отказов, мониторинг траектории |

## LangChain

| Дата | Пост |
|---|---|
| 2026-07-20 | IssueBench — how we evaluate Engine |
| 2026-07-21 | Agents need their own computer. Here's how to give them one safely — microVM, snapshot/fork, прокси кредов |
| 2026-07-22 | 3 years of graph engineering with LangGraph |
| 2026-07-23 | How we benchmark Deep Agents — Harbor, контейнерные задачи, lite-бенчмарк |
| 2026-07-23 | Towards automating eval engineering |

## Сквозные идеи канона

Полезно держать в голове при чтении нового: свежий пост обычно двигает одну из
этих линий, и стоит сказать, какую именно.

1. **Контекст — исчерпаемый ресурс.** От «пиши подробные промпты» к «грузи по
   требованию и не переспецифицируй»: progressive disclosure, skills, компакция,
   deferred определения инструментов.
2. **Харнесс важнее модели.** Что агент видит, чем управляет, как восстанавливается
   после падения, — определяет результат на длинном горизонте сильнее, чем выбор модели.
3. **Верификация — узкое место.** Детерминированные сигналы (типы, тесты, линтеры,
   формальные спецификации) замыкают петлю без человека.
4. **Один агент не масштабируется в ширину.** Отсюда planner/worker, swarm и
   отдельная инфраструктура слияния результатов.
5. **Экономика решает архитектуру.** Дорогая модель на планирование, дешёвая на
   исполнение — разница на порядки, а не на проценты.
6. **Эвалы врут.** Шум инфраструктуры, нестабильность прогонов, осведомлённость
   модели о тесте, reward hacking. Отсюда контейнерные бенчмарки и эвалы из инцидентов.
7. **Упорство — двусторонняя штука.** То же качество, что позволяет доводить
   многочасовую задачу, заставляет модель искать обход песочницы. Поэтому контроль
   переезжает с отдельного действия на траекторию.
8. **Агенту нужна своя машина.** Изолированное окружение, персистентная ФС,
   snapshot/fork для параллельных попыток, креды через прокси, полный аудит.
