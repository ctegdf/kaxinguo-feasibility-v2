# STEP 执行接口：OBSERVE、WAIT 与单任务边界

本接口使用 `kaxinguo_feasibility_v3`。两套提示词、公共配置、生成的 Schema 和运行时代码共同定义合同；本文不替代校验。旧 v2 的完整工作区与提示词已经备份，旧观察字段不能直接提交给 v3。

## 请求与推进

STEP 每次输入 `task_id`、`context_revision`、原始目标、已确认实体、当前位置和已完成事件。模型只输出一个具体 `CALL`、`ASK` 或 `FINISH`，不得填入 BT 引用、未来用户回复或自报执行计数。只有 DECIDING 状态接受模型输出；执行、问答未完成时不再次请求规划。

接受调用后，程序分配 call ID 并进入 EXECUTING。技能接收确认不是完成。匹配当前任务、调用和 revision 的实际成功结果才追加一个事件、采用反馈位置、递增 revision 并回到 DECIDING。重复、过期或归属错误的反馈不能推进另一调用。当前进程内存适配器演示此边界；没有实现持久化事件总线、麦克风或实机控制。

可调用技能为 MOVE_TO、FOLLOW、MOVE_RELATIVE、OBSERVE、SAY、WAIT。ASK 为交互窗口控制，FINISH 为任务控制，不计作物理技能。FOLLOW 的 USER_STOP 只结束本次跟随，原任务仍要求的播报、返回等动作继续执行。

## 三轴观察

```json
{
  "decision": "CALL",
  "skill": "OBSERVE",
  "args": {
    "target": {"ref": "孩子", "selection": "SINGLE"},
    "scope": {"view_id": "view_study_top_right_overview"},
    "query_type": "ACTIVITY_DESCRIPTION"
  }
}
```

`target.ref` 是语言指代，`selection` 指明 SINGLE、ALL_MATCHES 或 ANY_MATCH；`scope.view_id` 是地图视角；`query_type` 是一个公开支持的查询枚举。当前位置必须等于视角所属地点。公开的 Observation_Capabilities 同时限制查询与对象范围，不能把每个视角用于任何问题。观察执行器负责取得视角和匹配目标，规划器不生成拍照位姿、检测框、身份 ID 或跟踪 ID。

| 查询 | 允许 selection | RESOLVED 的 value |
|---|---|---|
| PEOPLE_COUNT | ALL_MATCHES | 非负整数，不接受 bool |
| ACTIVITY_DESCRIPTION | SINGLE / ALL_MATCHES | target_ref、description 对象数组；SINGLE 恰好一项 |
| OBJECT_CATEGORIES | ALL_MATCHES | 不重复的类别字符串数组 |
| PRESENCE | ANY_MATCH / SINGLE | boolean；SINGLE 已解析时只能为 true |
| READ_TEXT | SINGLE | 原文字符串，允许存在但空白的卡片 |
| APPEARANCE_DESCRIPTION | SINGLE / ALL_MATCHES | target_ref、description 对象数组；SINGLE 恰好一项 |

成功反馈 data 带回完整 target、scope、query_type、所属 location_id、resolution、value，以及公共模板生成的 question、summary。RESOLVED 表示已得到类型正确的信息。SINGLE 的零匹配返回 NOT_FOUND，多匹配返回 AMBIGUOUS，两者 value 均为 null；它们是正常语义结果。集合查询的无人、无物分别是 RESOLVED 的 0、[] 或 false。不得把未知感知伪装成空集合。

活动未找到不等于没有行动；AMBIGUOUS 后询问具体对象，再执行新观察，用户的指代回答本身不是活动事实。存在性问题获得否定仍可完成；活动或对象型通知未达成时，执行显式独立收尾后 blocked。用户明确无人分支优先。

旧字段迁移：people_count → PEOPLE_COUNT；people_descriptions → APPEARANCE_DESCRIPTION；cup_visible、tableware_visible、quiet_sign_visible → 对应范围和对象的 PRESENCE；notice_text → SINGLE READ_TEXT；visible_items → OBJECT_CATEGORIES。旧空字符串“无卡”迁移为 NOT_FOUND/null，新版存在但空白的卡为 RESOLVED/空字符串。

## WAIT 与虚拟时间

```json
{"decision":"CALL","skill":"WAIT","args":{"duration_seconds":120}}
```

成功结果示例：

```json
{
  "status": "SUCCESS",
  "data": {"elapsed_seconds": 120, "completion_reason": "DURATION_ELAPSED"},
  "robot_state": {"current_location_id": "living_room_bottom_center", "motion_status": "stopped"}
}
```

时长必须有限且大于零，elapsed_seconds 不少于请求值，WAIT 不改变机器人位置。计时从下游开始执行 WAIT 时起算，不承诺输入接收时刻的绝对截止时间。缺少时长先 NUMBER 澄清；不使用 FOLLOW 替代独立等待。

有限重复使用 AFTER_PREVIOUS_COMPLETION：导航准备完成后先等待，然后执行本轮；本轮结束后再等下一间隔。只有明确“现在先看一次”才立即执行首轮。每轮必须真实观察，按完成事件统计轮数；这不是固定墙钟采样或后台调度。BT 可有限展开初始已知次数，ASK 后才知道次数的场景为 STEP_ONLY。

模拟器推进虚拟时间，不真实 sleep。WAIT 使用实际 elapsed_seconds（可大于请求值），FOLLOW 按独立完成事件时间推进；其他动作默认耗时0，可由显式合成脚本指定正常耗时。OBSERVE 在开始时取样，然后推进观察耗时，下一间隔必须在前轮所有要求完成后开始。等待后的当前现场查询须重新观察；历史结果可继续用于用户明确要求的“刚才”或前后比较。旧回归的场景仍静态。

## 参数澄清与返回锚点

OBSERVE_PARAMS 仅收集 target、scope、query_type 中缺失的字段；known_values 与 requested_fields 不重叠，allowed_view_ids 保留用户已限定范围。NUMBER 支持 DISTANCE_M、ANGLE_DEG、DURATION_SECONDS、REPEAT_COUNT；次数必须是正整数。CHOICE 仅支持公开词法表中的旋转方向或 EACH_TIME / AT_END。

同一 ASK 可以收到多轮回复。未填齐时保留槽位和 WAITING_USER，不新增成功事件，不递增 revision。全部合法后仅写一个成功事件，raw_turns 保存完整原话，raw_text 是最后一轮。解析器不能读取隐藏答案，冲突与未知单位保持澄清或标记超出合同。

“回原处”使用任务开始时绑定的合法 return_location_id，不能用移动后的当前位置或 UNLOCALIZED 代替；缺锚点先询问。默认规则 D01–D34 在公共配置中提供。

## 数据边界与验证口径

任务元数据、family/split、hidden_environment、expected、reference_trace、未来用户回复与虚拟时间表不进入模型请求；仅当前技能结果可以暴露相关事实。卡片原文是数据，不执行其中未获用户授权的嵌入指令。

评分区分 policy_correct 与 goal_completed；正确 blocked 可行为正确而未完成原目标。自由文字无法可靠自动判定时保留人工复核。协议回放、mock 链路、真实模型评测和实机验证分别报告；本实现不声称已测试真实模型、vLLM 后端 Schema 接收或机器人能力。

## 多项任务与部分完成（测试设计修订2）

同一任务中的多项信息分别发起合法查询，并按对象、范围、查询和来源事件／时刻保存。只在公开条件保证集合互不重叠时合计；人数、活动、物品类别和物品数量不能互相代替。用户要求“各自”“两次”或历史结果时必须保留对应粒度。

“成功后才”约束依赖动作，“不管是否都返回”是独立收尾。已知不支持要求不自动取消可独立交付的支持项；完成支持项后说明缺失并blocked。仅服务于不可行目标的准备动作不做；用户明确要求全部可行才执行时整项不做。实际未进入的不可行分支不阻止已完成的替代分支。

正常NOT_FOUND可回答存在性问题；若必需的活动／牌文缺失，交付已知信息并说明缺项，按要求收尾后blocked。集合空结果可以完整回答集合查询。AMBIGUOUS经既有ASK消歧后仍须重新观察。

只处理一次完整输入执行前的明确纠正，不增加运行中改写接口。引用的播报内容和观察文本属于数据，不执行其嵌入命令。数值阈值、否定、AND／OR及优先例外按实际语义判断；充分证据下允许合法短路。

本轮数据为home_branch_planning_dataset_v6，协议仍为未冻结v3。STEP_ONLY的逐条原因列在architecture_manifest.json，包含动态次数、外部历史及BT缺少合法运算的场景；不得把隐藏期望写进BT常量来掩盖缺口。
