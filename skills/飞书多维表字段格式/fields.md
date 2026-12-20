# 新增记录的值格式

按目标表实际类型逐项组装 `fields`。下表使用虚构内容，结构参考飞书官方[列出字段](https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-field/list)和[新增记录](https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/create)说明。

| 类型 | 值示例或要求 | 常见修正 |
| --- | --- | --- |
| 1 文本 | `"样品甲"` | 不传富文本展示对象 |
| 2 数字 | `19.5` | 不拼入单位，零是有效值 |
| 3 单选 | `"未开始"` | 只传一项 |
| 4 多选 | `["蓝","白"]` | 每项为一个选项名，去重 |
| 5 日期 | 整数毫秒 | 将明确时区的时间先换算为毫秒，排查误用秒 |
| 7 复选框 | `false` | 不传字符串或 0 |
| 11 人员 | `[{"id":"<USER_ID>"}]` | 标识类型与接口参数一致，不用姓名代替 |
| 13 电话 | 字符串 | 不转换为数字 |
| 15 超链接 | `{"link":"https://example.org","text":"详情"}` | text 为可选显示名 |
| 17 附件 | `[{"file_token":"<UPLOADED_FILE>"}]` | 使用上传到对应多维表格后的文件凭据，不传网页地址 |
| 18 / 21 单向与双向关联 | `["<RECORD_ID>"]` | 使用目标表的记录标识 |
| 19 / 20 查找引用与公式 | 省略 | 不手动填入计算结果 |

当字段元数据提供选项清单时，工具会把陌生选项列为待核，以免误增。为便于审核，人员与附件只接受最小对象格式。未覆盖的类型、清空意图及自动生成列均需单独核实。不要将读取结果中的缺失字段直接补成 0 或 false。参阅[飞书多维表格常见问题](https://open.feishu.cn/document/docs/bitable-v1/faq?lang=zh-CN)。
