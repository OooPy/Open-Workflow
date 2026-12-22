# 淘宝订单优惠明细

有淘宝订单号后，使用自己的千牛登录会话获取该订单的消费者视角优惠明细，输出到本地 JSON。建议使用主订单号。平台能用子订单号定位到对应主单时，也可提交子订单号。

## 五步上手

1. 用 Python 3.11 或更新版本在本目录运行虚构演示。无需登录。

   ```sh
   python -X utf8 scripts/order_discounts.py --demo
   ```

2. 实际查询先安装依赖，再以独立浏览器配置启动 Chrome。以下为 Windows PowerShell 示例。

   ```powershell
   python -m pip install -r requirements.txt
   & "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" --remote-debugging-address=127.0.0.1 --remote-debugging-port=9319 --user-data-dir="$env:LOCALAPPDATA\OpenWorkflow\OrderDiscountChrome"
   ```

3. 在该 Chrome 登录自己的千牛商家账号，打开「已卖出的宝贝」，保持唯一一张同类页面。记录页面上可见的店铺显示名。账号被要求重新登录或验证时，在浏览器正常处理。
4. 将示例编号、店铺显示名和输出文件换成自己的值。订单号以文本传入。

   ```powershell
   python -X utf8 scripts/order_discounts.py 0000000001 --shop "样品店" --port 9319 --out output/order-discounts.json
   ```

5. 打开输出文件。查看「订单金额分项」及其子项。优惠的名称、金额和层级沿用明细显示。用子订单号查询时，整单金额保留主单标识，子订单栏只列目标子单及平台明示的优惠说明。

## 结果口径

- 金额用人民币元的十进制字符串表示。优惠负号和运费等正向分项分别保留。
- 商家实收、消费者实付和先用后付待付分别输出。平台缺少的可选金额保持空值。
- 订单页不可访问、返回的订单号对不上、优惠明细未出现或金额对账失败时，退出码为 2，不写成功结果。已存在的输出文件保留。
- 测试使用虚构订单和浏览器模拟响应。真实订单文件和店铺配置保存在使用者本机。
