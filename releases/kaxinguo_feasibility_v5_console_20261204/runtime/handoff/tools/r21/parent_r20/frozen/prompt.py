"""Static R7 slots insertion retained verbatim by R8 and R9."""
ANCHOR = "args包含scope={view_id,可选region_ref}、query={question,answer_type}，以及可选subjects数组。"
SLOTS = "view_id 选当前地点可用的视角。query.question 表达要知道的事实，subjects.ref 可绑定被查对象。region_ref 只填写原指令或已确认上下文限定的视野内空间范围。问及物品本身且没有区域限定时，scope 只写 view_id。例：“有几个碗？”不填 region_ref；“桌面左侧有几个碗？”在支持该区域的视角填 region_ref=\"桌面左侧\"。两问的 answer_type 均为 NUMBER。"
