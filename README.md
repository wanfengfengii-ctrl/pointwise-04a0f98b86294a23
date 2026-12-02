# 溪桥科学馆双屏讲解排练服务

撰稿员把标本图卡和讲词编排到左右屏，校样员核对并发行固定画面。值班员可以独立换画，按原号截取确曾同时在屏的两帧，再把本场实显、定稿出处和成功截册交给下一班。服务使用 Python 3.11 标准库和 SQLite。

## 本机运行

```sh
python3 -B -m handover.http --workdir ./rehearsal-data --port 8765 --seed
python3 -B demo.py
python3 -B check_project.py
```

服务只监听 `127.0.0.1`。`--seed` 显式登记 `samples/` 中的图卡与场次。同值复用，遇到同键异值时整次初始化拒绝。用同一工作目录启动即可重开。省略 `--seed` 时不导入任何样例。演示独立使用测试临时目录，沿真实 HTTP 路径备稿、校样、上屏、截册、交班并重开复领。直接运行完整测试也可用 `python3 -B -m unittest discover -s tests -t .`。

## 请求顺序

POST 请求使用 JSON 对象，GET 请求的参数放在查询串。示例场次为 `creek-tour`，左右屏分别为 `west` 和 `east`。

| 请求 | 参数 | 成功响应 |
| --- | --- | --- |
| `POST /seed` | 空对象 | 样例场次、插入与复用素材 |
| `POST /assets` | `cards` 为图卡数组，每项含 `card_id`、`content`、`width`、`height` | 插入与复用卡号 |
| `GET /assets` | `asset_id` | 固定素材 |
| `POST /revise` | `left`、`right` 为提示数组 | `revision_id` 和按屏有序、已解析素材的提示 |
| `POST /proof` | `revision_id` | `status` 为 `passed`、`confirmation`、`frames` |
| `POST /publish` | `revision_id`、`confirmation` | `edition_id`、`revision_id` 和两屏固定 `frames` |
| `GET /edition` | `edition_id` | 原定稿 |
| `POST /show` | `op_id`、`scene_id`、`screen_id`、`edition_id`、`position` | 实显 `number`、定稿出处和 `frame` |
| `GET /view` | `scene_id`、`screen_id` | `status` 为 `shown`、`empty` 或 `pending`，`appearance` 为当前实显或空 |
| `POST /request_capture` | `capture_id`、`scene_id`、`left_screen`、`right_screen` | `signed` 记录的 `original.left`、`original.right` 和 `receipt`，或 `pending` 记录 |
| `GET /read_capture` | `capture_id` | 同一待查结局或固定签件 |
| `POST /close_shift` | `shift_id`、`scene_id` | 封存的 `contents`，内含定稿出处、分屏实显和成功截册索引 |
| `GET /read_shift` | `shift_id` | 原封存目录 |
| `GET /referenced_capture` | `shift_id`、`capture_id` | 该目录所列截册的原件及首执 |

提示示例为 `{"position":0,"text":"甲","asset_id":"fern"}`。每屏可单独使用位置 0。讲词与图卡至少提供一项，纯空帧写成 `{"position":0,"empty":true}`，空屏提示清单写成 `[]`。非空提示的卡框为 160×80 像素，左沿固定为 16，上沿为 `16 + 96 × position`。图卡在框内等比缩放并整数居中。边长向下取整，最小为 1 像素。样例的 320×160 蕨叶卡显示为 160×80，120×120 方解石卡显示为 80×80。

`show` 的实显号在同一场次的同一块屏上独立递增。重投原操作只复领其实际结果。截册左右屏号须按场次顺序提交。待查返回 HTTP 202，原号同参重投可恢复办理。签发固定双方实显和首执，此后用同号同参复投或查询均领取同一份。交班封存时只列已经签发的截册。

参数格式错误返回 400，未知资源返回 404，同号异参、素材冲突或未确认校样返回 409，非法位置、引用和画面输入返回 422。错误响应含 `error` 和 `message`。换画已登记但尚未提交期间，查询仍显示上一任次。屏端读取暂不可用时报告待查，写入仍可独立办理。
