"""下载清单。店铺、平台角色和凭据均由使用者在本机配置。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Report:
    title: str
    platform: str
    source: str
    window: str
    route: str
    mode: str = "profile"
    target: str = ""


TAOBAO = (
    ("taobao-shop-daily", "店铺日报", "生意参谋个人空间", "昨日", "店铺整体 → 分日 → 最近 1 天 → 下载", "sycm", "店铺级日报"),
    ("taobao-shop-flow", "店铺流量来源", "生意参谋个人空间", "昨日", "店铺流量来源 → 分日 → 最近 1 天 → 下载", "sycm", "店铺流量来源数据"),
    ("taobao-product-data", "商品排行", "生意参谋商品排行", "单日", "按统计时间选单日 → 下载", "taobao_product", ""),
    ("taobao-product-flow", "商品流量来源", "生意参谋个人空间", "昨日", "商品日报级流量来源 → 选择商品范围 → 分日 → 下载", "sycm", "商品日报级流量来源"),
    ("taobao-product-keywords", "商品搜索关键词", "生意参谋个人空间", "昨日", "商品日报级搜索关键词 → 选择商品范围 → 分日 → 下载", "sycm", "商品日报级搜索关键词"),
    ("taobao-shop-keywords", "店铺关键词", "生意参谋流量监控", "单日", "关键词助手 → 选统计日 → 下载搜索词明细", "taobao_keywords", "https://sycm.taobao.com/flow/monitor/keyword_assistant"),
    ("taobao-alipay-funds", "支付宝资金流水（历史/按需）", "支付宝商家中心", "交易时间窗", "商家账房 → 资金流水 → 选择交易日期 → 导出明细", "profile", "https://b.alipay.com/page/mbillexprod/account/detail"),
    ("taobao-official-orders", "官方订单原件", "千牛订单", "近三个月滚动", "所有订单 → 选择下单时间及全部状态 → 导出订单原件 → 下载历史任务", "profile", "https://qn.taobao.com/"),
    ("taobao-order-discount-details", "逐商品订单优惠（历史/按需）", "千牛订单", "付款单日", "取官方订单原件 → 按付款日选订单 → 查询订单详情的逐商品优惠。此源没有可替代的整表下载按钮。", "provider", ""),
    ("taobao-consumer-discount-details", "消费者视角订单优惠", "千牛订单", "付款单日", "取官方订单原件 → 按付款日选订单 → 查询订单详情的消费者优惠。此源没有可替代的整表下载按钮。", "provider", ""),
    ("taobao-smart-discount-bill", "智能优惠红包核销", "千牛账房", "核销单日", "智能优惠 → 红包核销 → 按核销日筛选 → 导出原件或续查本次任务", "profile", "https://qn.taobao.com/home.htm/whale-accountant/redShopDiscount?source=qianniuhome"),
    ("taobao-dmp-product", "达摩盘商品级", "达摩盘", "日期窗", "数据探索模板 → 商品维度 → 设置日期 → 生成 → 下载中心", "profile", "https://dmp.taobao.com/index_new.html?source=qncaidan#!/explore/template-list"),
    ("taobao-dmp-shop", "达摩盘店铺级", "达摩盘", "日期窗", "数据探索模板 → 店铺维度 → 设置日期 → 生成 → 下载中心", "profile", "https://dmp.taobao.com/index_new.html?source=qncaidan#!/explore/template-list"),
    ("taobao-wxt-daily", "万相台账户分日（按需）", "万相台", "分日日期窗", "账户报表 → 日期窗 → 分日 → 导出", "profile", "https://one.alimama.com/index.html#!/report/account"),
    ("taobao-wxt-scene", "万相台场景（按需）", "万相台", "日期窗", "账户报表 → 场景维度 → 日期窗 → 导出", "profile", "https://one.alimama.com/index.html#!/report/account"),
    ("taobao-wxt-plan", "万相台计划（按需）", "万相台", "日期窗", "计划报表 → 日期窗 → 导出并核对计划维度", "profile", "https://one.alimama.com/index.html#!/report/campaign"),
    ("taobao-wxt-product", "万相台商品", "万相台", "15 日分天", "商品推广报表 → 日期窗 → 商品维度分日 → 导出", "profile", "https://one.alimama.com/index.html#!/report/item_promotion"),
    ("taobao-wxt-crowd", "万相台人群", "万相台", "15 日分天", "人群报表 → 日期窗 → 人群维度 → 导出", "profile", "https://one.alimama.com/index.html#!/report/crowd"),
    ("taobao-wxt-content", "万相台内容（按需）", "万相台", "日期窗", "内容推广报表 → 日期窗 → 导出", "profile", "https://one.alimama.com/index.html#!/report/other_promotion"),
    ("taobao-wxt-region", "万相台地域", "万相台", "15 日分天", "地域报表 → 日期窗 → 地域维度 → 导出", "profile", "https://one.alimama.com/index.html#!/report/area"),
    ("taobao-paid-scene", "万能查数付费分场景", "万相台万能查数", "近 30 日", "万能查数 → 查看场景面板 → 保存面板表格原始可见行", "profile", "https://one.alimama.com/index.html#!/report/ai-report"),
    ("taobao-market-shop", "生意参谋行业市场", "生意参谋行业分析", "滚动窗口", "行业大盘 → 选择自己的类目和日期窗 → 下载或保存表格", "profile", "https://sycm.taobao.com/portal/home.htm"),
    ("taobao-jst-orders", "淘宝 ERP 订单地区", "聚水潭开放平台", "付款日", "使用已授权应用按店铺和时间分页查订单 → 保存地区所需字段", "provider", ""),
)

JD = (
    ("jd-shop-daily", "POP 店铺交易概况", "商智 POP", "昨日", "查询昨日 → 分天下载 → 确定", "jd", "overview"),
    ("jd-flow-sources", "POP 店铺流量来源", "商智 POP", "昨日", "查询昨日 → 按天、四级渠道 → 下载中心", "jd", "flow"),
    ("jd-product-detail", "POP 商品销售 SPU 明细", "商智 POP", "昨日", "查询昨日 → SPU → 按天 → 下载中心", "jd", "spu"),
    ("jd-keyword-rank", "POP 商品搜索词排名", "商智 POP", "单日", "商品关键词 → 选择日期和商品 → 查询 → 下载数据 → 含排名", "profile", "https://jdsz.jd.com/squidweb/view/flow/rankLocation.html"),
    ("jd-industry-summary", "行业概览", "商智行业", "单日", "行业概览 → 选择自己的类目和日期 → 下载数据 → 汇总下载", "profile", "https://jdsz.jd.com/szweb/view/industry/industrySummary.html"),
    ("jd-industry-hot-keywords", "行业搜索热词", "商智行业", "日期窗", "行业热词 → 搜索词 → 选自己的类目和日期 → 查询 → 下载", "profile", "https://jdsz.jd.com/squidweb/view/industry/hotKeywords.html"),
    ("jd-paid-detail", "POP 京准通推广 SKU 明细", "京准通 POP", "15 日分天", "自定义报表 → 每日数据 → 选 SKU 明细与日期 → 下载中心", "profile", "https://jzt.jd.com/custom-report/#/list"),
    ("jd-sku-detail", "POP 商品销售 SKU 明细", "商智 POP", "单日", "商品明细 → SKU → 选择日期 → 下载数据 → 下载中心", "profile", "https://jdsz.jd.com/szweb/view/product/productDetail.html"),
    ("jd-product-catalog", "POP 在售商品清单", "京麦商品", "时点快照", "商品管理 → 售卖中 → 导出所选范围全部字段 → 下载任务", "profile", "https://wares-jdm.jd.com/ware/wareList?activeTab=OnsaleWare&businessModel=0"),
    ("jd-settled-bills", "POP 已结算交易汇总及费用明细", "京麦财务", "下单时间近 30 日", "对账中心 → 已结算 → 清空结算日期 → 按下单时间查询 → 导出全部字段 → 下载同一任务两页", "profile", "https://shop.jd.com/jdm/finance/reconciliationCenter/orderSettleBill?formCeconciiFlag=true"),
    ("jd-pop-marketing-reconciliation", "POP 营销对账", "京麦财务", "完整下单日", "财务中心 → 营销对账 → 按下单时间筛选 → 导出订单和 SKU 优惠明细", "profile", "https://shop.jd.com/"),
    ("jd-order-export", "POP 订单原件", "聚水潭开放平台", "付款日", "按授权店铺、时间窗口和分页拉取业务字段。京麦历史下载流程见说明。", "provider", ""),
    ("jd-self-shop-daily", "自营交易概况", "商智自营", "昨日", "自营账号 → 交易概况 → 昨日 → 分天下载", "jd", "overview"),
    ("jd-self-product-detail", "自营商品 SPU 明细", "商智自营", "昨日", "自营账号 → 商品明细 → SPU → 分天 → 下载中心", "jd", "spu"),
    ("jd-self-paid-detail", "自营京准通推广 SKU 明细", "京准通自营", "15 日分天", "用自营账号进入每日数据模板 → SKU 明细 → 生成并下载", "profile", "https://jzt.jd.com/custom-report/#/list"),
    ("jd-self-product-catalog", "自营全部商品清单", "京麦自营商品", "时点快照", "商品管理 → 全部商品 → 导出本次范围和字段 → 下载任务", "profile", "https://wares-jdm.jd.com/ware/wareList?businessModel=1&activeTab=AllWare"),
    ("jd-self-finance-bills", "自营应付账款明细", "VC 财务", "单据日期近 30 日", "VC 应付账款 → 按单据日期查询 → 导出 → VC 任务中心按本次任务下载", "profile", "https://vcnew.jd.com/finance/settleAccountsPayable"),
    ("jd-self-order-export", "自营销售订单", "京东物流云仓", "创建时间近 30 日至当前", "数据中心 → 销售订单报表 → 选择自己的方案 → 普通导出 → 下载中心", "profile", "https://o.jdl.com/"),
    ("jd-self-inventory-overview", "自营库存总览（历史/按需）", "商智自营", "时点快照", "供应链分析 → 库存总览 → 下载中心", "profile", "https://jdsz.jd.com/"),
    ("jd-self-inventory-detail", "自营库存明细（历史/按需）", "商智自营", "时点快照", "供应链分析 → 库存明细 → 选择适用仓库及范围 → 下载中心", "profile", "https://jdsz.jd.com/"),
)


CATALOG = {
    report_id: Report(title, platform, source, window, route, mode, target)
    for platform, rows in (("taobao", TAOBAO), ("jd", JD))
    for report_id, title, source, window, route, mode, target in rows
}

ALIASES = {
    "taobao-shop": "taobao-shop-daily",
    "taobao-flow": "taobao-shop-flow",
    "taobao-product": "taobao-product-data",
    "jd-overview": "jd-shop-daily",
    "jd-flow": "jd-flow-sources",
    "jd-product": "jd-product-detail",
}
