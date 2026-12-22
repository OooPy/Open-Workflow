from contextlib import contextmanager
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

from openpyxl import Workbook
from playwright.sync_api import Page, sync_playwright
import pytest


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from browser_reports import (  # noqa: E402
    JD_PAGES, JD_QUEUE, SHANGHAI, SYCM, TAOBAO_SAVED,
    download_jd, download_taobao_product, download_taobao_saved,
)


SHOP = "样品店"
DAY = "2030-05-01"
DOWNLOAD_LINK = '<a href="#" onclick="window.fixtureDownloaded=true">下载</a>'


@pytest.fixture
def page(tmp_path, monkeypatch):
    class Attachment:
        suggested_filename = "test.csv"

        def save_as(self, path):
            Path(path).write_text("a,b", encoding="utf-8")

    class Pending:
        value = Attachment()

    @contextmanager
    def fixture_download(page, **kwargs):
        page.evaluate("window.fixtureDownloaded=false")
        yield Pending()
        assert page.evaluate("window.fixtureDownloaded"), "所选控件没有发起模拟下载"

    monkeypatch.setattr(Page, "expect_download", fixture_download)
    artifacts = tmp_path / "browser-artifacts"
    artifacts.mkdir()
    profile = tmp_path / "browser-profile"
    profile.mkdir()
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            profile, accept_downloads=True, artifacts_dir=artifacts,
        )
        try:
            yield context.pages[0]
        finally:
            context.close()


def fulfill(route, html):
    route.fulfill(content_type="text/html; charset=utf-8", body=f"<b>{SHOP}</b>{html}")


@pytest.mark.parametrize("kind", ["overview", "flow", "spu"])
def test_jd_download_and_resume(page, tmp_path, kind):
    day = (datetime.now(SHANGHAI).date() - timedelta(days=1)).isoformat()
    now = datetime.now(SHANGHAI)
    state = tmp_path / "state.json"
    count = 0
    order = []
    queue_name = "流量来源" if kind == "flow" else "商品明细"
    menu = "下载" if kind == "spu" else "下载数据"
    html = f"""
      <ul><li class="jmt-combo-date-picker-list-tag">实时</li>
      <li class="jmt-combo-date-picker-list-tag">昨天</li></ul>
      <button onclick="document.getElementById('echo').textContent='当前：{day}'">查询</button>
      <div id="echo" class="jmt-combo-date-picker-echo-item"></div>
      <a>SPU</a><div class="summary-card-index-main-info">10</div>
      <button>{menu}</button>
      <span class="jmt-dropdown-option-label">分天下载</span>
      <section role="dialog">
        <input type=radio name=mode value=segment>
        <input type=radio name=compare value=0>
        <input type=radio name=depth value=level4>
        <button onclick="confirmExport()">确定</button>
        <span hidden id="link">{DOWNLOAD_LINK}</span>
      </section>
      <script>
      function confirmExport() {{
        if ({json.dumps(kind)} === 'overview') document.querySelector('#link a').click();
        else fetch('/mock-submit', {{method: 'POST'}});
      }}
      </script>"""

    def route_request(route):
        nonlocal count
        url = route.request.url
        if url == JD_PAGES[kind]:
            fulfill(route, html)
        elif url == JD_QUEUE:
            order.append("queue")
            rows = [now - timedelta(minutes=5)] + ([now] if count else [])
            table = "".join(
                f"<tr><td>{stamp:%Y-%m-%d %H:%M:%S}</td><td>{queue_name} {day} "
                f"分天下载 不包括对比时间 已完成 {DOWNLOAD_LINK}</td></tr>"
                for stamp in rows
            )
            fulfill(route, f'<button onclick="location.reload()">刷新</button><table>{table}</table>')
        elif url.endswith("/mock-submit"):
            count += 1
            order.append("submit")
            route.fulfill(body="ok")
        else:
            route.abort()

    page.context.route("**/*", route_request)
    downloaded = download_jd(page, kind, SHOP, day, tmp_path, state)
    assert downloaded.read_text() == "a,b"
    if kind == "overview":
        assert not state.exists()
        assert count == 0
    else:
        assert order[:2] == ["queue", "submit"]
        assert count == 1
        resumed = tmp_path / "resume"
        resumed.mkdir()
        assert download_jd(page, kind, SHOP, day, resumed, state).read_text() == "a,b"
        assert count == 1


@pytest.mark.parametrize("name", ["店铺级日报", "店铺流量来源数据"])
def test_taobao_saved_uses_own_report_id(page, tmp_path, name):
    class Reply:
        ok = True

        def json(self):
            return {"data": {"status": 1, "url": "https://oss-example.aliyuncs.com/report"}}

        def body(self):
            return b"PK\x03\x04example"

        def dispose(self):
            pass

    class PageWithFixtureReplies:
        @property
        def request(self):
            return self

        def get(self, url, **kwargs):
            requested.append(url)
            return Reply()

        def __getattr__(self, key):
            return getattr(page, key)

    requested = []
    report_list = (
        '<table><tr><td>其他报表</td><td><a href="?reportId=5">编辑</a></td></tr>'
        f'<tr><td>{name}</td><td><a href="?reportId=9">编辑</a><button>下载</button>'
        '</td></tr></table>'
    )

    def route_request(route):
        url = route.request.url
        if url == TAOBAO_SAVED:
            fulfill(route, report_list)
        elif url.startswith(SYCM) and urlsplit(url).query == "reportId=9":
            fulfill(route, "")
        else:
            route.abort()

    page.context.route("**/*", route_request)
    path = download_taobao_saved(PageWithFixtureReplies(), SHOP, name, tmp_path)
    assert path.suffix == ".xlsx"
    assert requested[0].endswith("reportId=9")
    assert requested[1] == "https://oss-example.aliyuncs.com/report"


def test_taobao_product_binds_day_and_download(page, tmp_path):
    def route_request(route):
        assert route.request.url.startswith(f"{SYCM}/cc/item_rank?")
        link = DOWNLOAD_LINK.replace("<a ", '<a class="sycm-cc-item-rank-download" ')
        fulfill(route, f"<div>统计时间 {DAY}</div>{link}")

    page.context.route("**/*", route_request)
    assert download_taobao_product(page, SHOP, DAY, tmp_path).read_text() == "a,b"


def validate(platform, kind, raw, result, shop=SHOP):
    return subprocess.run(
        [
            sys.executable, "-B", "-X", "utf8", str(PROJECT / "report_files.py"),
            platform, kind, str(raw), DAY, shop, str(result),
        ],
        capture_output=True, encoding="utf-8", check=False,
    )


def test_native_jd_flow_headings_and_gb18030(tmp_path):
    raw = tmp_path / "report.csv"
    raw.write_text(
        "时间,一级渠道,二级渠道,引入商详访客数,引入成交金额,引入成交单量\n"
        f"{DAY},站内,,30,330,5\n{DAY},站内,搜索,10,120,2\n{DAY},站内,推荐,20,210,3\n",
        encoding="gb18030",
    )
    result = tmp_path / "result.json"
    checked = validate("jd", "flow", raw, result)
    assert checked.returncode == 0, checked.stderr
    summary = json.loads(result.read_text(encoding="utf-8"))
    assert summary["分日"][0]["成交金额"] == "330"


def test_taobao_saved_checks_native_excel_date_and_shop(tmp_path):
    raw = tmp_path / "report.xlsx"
    workbook = Workbook()
    workbook.active.title = "说明"
    sheet = workbook.create_sheet("data")
    sheet.append(["统计日期", "店铺名称", "访客数", "支付买家数", "支付转化率", "支付金额"])
    sheet.append([datetime.fromisoformat(DAY), SHOP, 20, 2, "10%", "80.50"])
    workbook.save(raw)
    result = tmp_path / "result.json"
    checked = validate("taobao", "shop", raw, result)
    assert checked.returncode == 0, checked.stderr
    assert validate("taobao", "shop", raw, result, "另一家店").returncode == 2


def test_jd_native_spu_without_date_uses_task_day(tmp_path):
    raw = tmp_path / "report.csv"
    raw.write_text("SPU,成交金额,成交单量,商品访客数\n001234,46,2,18\n", encoding="utf-8")
    result = tmp_path / "result.json"
    checked = validate("jd", "spu", raw, result)
    assert checked.returncode == 0, checked.stderr
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["日期来源"] == "京东商智单日导出任务"
    assert data["分日"][0]["日期"] == DAY


def test_entry_runs_only_requested_report_and_reuses_verified_result(tmp_path, monkeypatch):
    import daily_reports

    day = (datetime.now(SHANGHAI).date() - timedelta(days=1)).isoformat()
    calls = []

    def fixture_source(report, args, state, scratch):
        calls.append(report.target)
        target = scratch / "原件.csv"
        target.write_text(
            "日期,访客数,成交客户数,成交金额,成交单量\n"
            f"{day},20,3,80,3\n", encoding="utf-8",
        )
        return target

    monkeypatch.setattr(daily_reports, "download", fixture_source)
    argv = ["jd-overview", "--shop", SHOP, "--port", "9319", "--out", str(tmp_path)]
    assert daily_reports.main(argv) == 0
    assert daily_reports.main(argv) == 0
    assert calls == ["overview"]
    assert len(list(tmp_path.rglob("回执.json"))) == 1


def test_download_catalog_and_provider_dispatch(tmp_path, capsys):
    import daily_reports
    from download_catalog import CATALOG

    assert len(CATALOG) == 43
    assert daily_reports.main(["--list", "--platform", "taobao"]) == 0
    listed = capsys.readouterr().out.splitlines()
    assert len(listed) == 23
    assert all(line.startswith("taobao-") for line in listed)
    assert daily_reports.main(["jd-settled-bills", "--describe"]) == 0
    assert "下单时间" in capsys.readouterr().out
    config = tmp_path / "connector.local.json"
    config.write_text(
        json.dumps({
            "report": "taobao-jst-orders",
            "program": sys.executable,
            "args": [
                "-c",
                "from pathlib import Path; import sys; Path(sys.argv[1], 'sample.csv').write_text('a,b\\n1,2')",
                "$output",
            ],
        }),
        encoding="utf-8",
    )
    assert daily_reports.main([
        "taobao-jst-orders", "--shop", SHOP, "--profile", str(config), "--out", str(tmp_path),
    ]) == 0
    receipt, = tmp_path.rglob("回执.json")
    assert json.loads(receipt.read_text(encoding="utf-8"))["来源"] == "连接器"
    assert receipt.with_name("原件.csv").read_text().splitlines() == ["a,b", "1,2"]
    assert not (receipt.parent / "结果.json").exists()


def test_profile_configures_queue_and_recovers_only_bound_task(page, tmp_path):
    from download_catalog import CATALOG
    from download_profile import download_profile

    report_id = "taobao-wxt-product"
    report = CATALOG[report_id]
    queue_url = "https://one.alimama.com/mock-downloads"
    submissions = []

    def route_request(route):
        if route.request.url == queue_url:
            rows = ["old-task"] + (["new-task"] if submissions else [])
            table = "".join(
                f"<tr><td class='task'>{task}</td><td>商品推广 {DAY} {DOWNLOAD_LINK}</td></tr>"
                for task in rows
            )
            fulfill(route, f"<table>{table}</table><button onclick='location.reload()'>刷新</button>")
        elif route.request.url.endswith("/mock-submit"):
            submissions.append(route.request.method)
            route.fulfill(body="ok")
        elif urlsplit(route.request.url).hostname == "one.alimama.com":
            fulfill(
                route,
                "<input id='end'><button onclick=\"fetch('/mock-submit', {method:'POST'})\">导出</button>",
            )
        else:
            route.abort()

    page.context.route("**/*", route_request)
    config = {
        "report": report_id,
        "steps": [{"action": "fill", "selector": "#end", "value": "$date"}],
        "checks": [{"action": "read_value", "selector": "#end", "value": "$date"}],
        "export": {
            "mode": "queue", "selector": "button:text-is('导出')",
            "queue": {
                "url": queue_url, "ready": "table", "rows": "tr", "key": ".task",
                "match": ["商品推广", "$date"], "download": "a:text-is('下载')",
                "refresh": "button:text-is('刷新')",
            },
        },
    }
    variables = {"shop": SHOP, "date": DAY}
    state = tmp_path / "export.json"
    assert download_profile(page, report, config, variables, state, tmp_path).read_text() == "a,b"
    assert submissions == ["POST"]
    resume = tmp_path / "resume"
    resume.mkdir()
    assert download_profile(page, report, config, variables, state, resume).read_text() == "a,b"
    assert submissions == ["POST"]


def test_profile_rejects_third_party_origin():
    from download_profile import profile_url

    with pytest.raises(ValueError, match="HTTPS"):
        profile_url("https://jdsz.jd.com.example.test/report", "jd")


@pytest.mark.parametrize("mode", ["download", "table"])
def test_profile_direct_and_visible_table_modes(page, tmp_path, mode):
    from download_catalog import CATALOG
    from download_profile import download_profile

    report = CATALOG["jd-industry-summary"]
    page.context.route(
        "**/*",
        lambda route: fulfill(
            route,
            f'<div id="date">{DAY}</div>{DOWNLOAD_LINK}'
            '<table><tr><th>商品</th></tr><tr><td>样例</td></tr></table>',
        ),
    )
    profile = {
        "checks": [{"action": "read_text", "selector": "#date", "value": "$date"}],
        "export": {"mode": mode, "selector": "table" if mode == "table" else "a:text-is('下载')"},
    }
    raw = download_profile(
        page, report, profile, {"shop": SHOP, "date": DAY}, tmp_path / "state.json", tmp_path,
    )
    data = raw.read_text(encoding="utf-8-sig").splitlines()
    assert data == (["商品", "样例"] if mode == "table" else ["a,b"])
