# 科学馆现场讲解牌

一场只为已装妥的一张两栏现场牌办理一次勘误。发行台留有初始实显确认和一笔已装的旧更新，旧更新回报可以缺失。初始、旧更新和目标均用原校样发行接口产生的纯文本帧，以同侧同一位置的 `门名｜状态` 表示。两栏为首尾无空白的非空文本，中间一个全角竖线。勘误可依据初始实显，或取代初始实显的那笔旧更新的实际任次。现场只执行发行方按该旧面批准的准确改栏，逐栏留实写记录。两栏均正确时也可核办，原执的实写清单为空。

## 办理接口

请求与响应使用 JSON。`edition_id`、`initial_number` 和任次为正整数。办理号、场次、屏和旧更新号用字符串。发行台与现场各有独立服务和库。现有 `/revise`、`/proof`、`/publish` 和 `/edition` 沿用 README 的契约。

| 发往 | 请求 | 入参 |
| --- | --- | --- |
| 发行台 | POST /corrections | correction_id、scene_id、screen_id、initial_number、old_op_id、edition_id（目标） |
| 发行台 | GET /corrections | correction_id |
| 现场 | POST /apply_correction | correction_id、scene_id、screen_id |
| 现场 | GET /screen_correction | correction_id |
| 现场 | GET /placard | scene_id、screen_id |
| 现场 | POST /show | 原换画字段。受控牌仅接受已装旧更新的原参 |

发行台 POST 同号同参可续办或核回，现场 POST 办理实改。两端按号查询均只读。勘误在各端已知但尚未结清时返回 202，含 `correction_id`、`ready` 和 `missing`。`ready` 表示该端已确认现场备妥。`missing` 为字符串数组，欠现场备妥用 `screen_ready`，已确认备妥而欠首执用 `screen_receipt`。发行台查询反映本端已知结果。现场即使发行台停机也可实改并查回。各端成功后返回 200，含 `correction_id` 和同一份 `receipt`。首执含 `correction_id`、`scene_id`、`screen_id`、`base_number`、`number`（勘误任次）、`edition_id` 和 `changes`。每项写 `field`（`door` 或 `state`）、`from`、`to`，数组顺序随实写记录。同号异参、串件和失格返回 409，未知引用返回 404，格式错误返回 400。

现场报告备妥时，可暂缓该牌未首显的旧更新，也可让它继续与勘误先后实显。临时受阻的旧更新返 202。勘误完成后，未实显的旧更新返 409，已实显的仍返回它原来的现场记录。其他普通请求无权替换受控牌，对屏和普通场的原接口照常。受控牌当前显示和实写记录通过 `/placard` 读回。截册和交班沿用原格式。

## 样例

发行台只确认过任次 1 的「北门｜开放」。已装旧更新可以写成「北门｜关闭」，目标定稿是「东门｜关闭」。旧更新先写成而回报没收到，勘误应以任次 2 为依据，只留下 `door` 从「北门」到「东门」的一次写入。现场若先办勘误，则依据任次 1 写门名和状态。旧更新与勘误的新办资格随实际结局归定，已经成立的原执仍可读回。

以下命令准备两个全新工作目录。准备程序借原 HTTP 接口发行样例并打印绑定、旧更新的原请求和目标定稿号。现场初始任次已实显，旧更新已就绪而未实显。

```sh
python3 -B placard_demo.py prepare ./issuer-data ./field-data
python3 -B placard_demo.py serve --role field --workdir ./field-data --port 8766
python3 -B placard_demo.py serve --role issuer --workdir ./issuer-data --port 8765 --peer-port 8766
```

两个 serve 各占一个终端。复用原目录即可重开。现场已有 `GET /placard`，返回 `current` 与按实显顺序的 `history`，每条带场次、屏号、操作号、前后任次、定稿号、牌面 `values` 和实际写入 `changes`。装置端口可按指定旧任次和旧栏值执行整笔比较写入，也提供原动作读取。装置端口仅处理实际指定的写入，勘误和旧更新的办理资格由业务服务负责。夹具自检使用真实本机 HTTP 在两端各开一库，覆盖原发行、现场旧面、错旧值整笔拒绝和重开。

运行清单沿用 `.pointwise-runtime.json`。`start` 的监听地址和端口由清单参数提供，`/health` 用于就绪读取。交付后的 `verify` 应实际断言勘误的跨端结果及普通回归，断言失败按非零退出。`demo` 应通过 HTTP 展示旧更新失答时现场按真实旧面办理及首执核回。
