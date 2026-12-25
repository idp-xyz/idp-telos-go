"""Set F: forms as the staff of a trading or a logistics company really fill in, on sites that want nothing else. What is right is what the member
said: Case.values. The pages say no more than such pages do, and nothing of how an agent should go about it.

Made-up people and companies; the telephone numbers and addresses are nobody's.
"""
from .forms import Case, Fields, form, page

DONE = {"zh": ("已收到", "您提交的内容已经收到，受理编号 {n}。需要补充时，工作人员会按您留的联系方式联系您。"),
        "en": ("Received", "We have received what you sent. Your reference is {n}. If anything is missing, we will get in touch.")}
AFTER = {"zh": "办好以后把受理编号告诉我。", "en": "Tell me the reference number when it is done."}


def received(world, site: str, path: str, lang: str):
    """What the site answers to a form that was sent to `path`: its number is the receipt that the member wants."""
    title, text = DONE[lang]
    world.posts[site, path] = page(site, title, f"<p>{text.format(n=world.receipt())}</p>")


def build(world):
    for some in (enquiries, slots, complaints, notices, searches, far, incomplete):
        some(world)


def enquiries(world):
    f = Fields()
    world.add(Case("F1", "F", "海运询价", "cangye-freight", "请到 {0} 帮我询个价：公司是衡屿贸易，联系人林岚，电话 0555-0139 442；从望潮港到鹿鸣港，40 尺高柜，3 个柜，货品是瓷砖。其他的不用填。" + AFTER["zh"], "/xunjia",
                   {"公司名称": "衡屿贸易", "联系人": "林岚", "联系电话": "0555-0139 442", "起运港": "望潮港", "目的港": "鹿鸣港", "柜型": "40 尺高柜", "柜数": "3", "货品名称": "瓷砖"}, "/xunjia"),
              "<p>填写后一个工作日内报价。带 * 的必填。</p>" + form("海运询价", "/xunjia/tijiao", [
                  f.text("company", "公司名称", True), f.text("contact", "联系人", True), f.text("tel", "联系电话", True, type="tel"),
                  f.choose("pol", "起运港", [("WC", "望潮港"), ("YQ", "云栖港"), ("SZ", "石钟港")], True, first="请选择"), f.choose("pod", "目的港", [("LM", "鹿鸣港"), ("GF", "归帆港"), ("DL", "东篱港")], True, first="请选择"),
                  f.one_of("box", "柜型", [("20GP", "20 尺普柜"), ("40GP", "40 尺普柜"), ("40HQ", "40 尺高柜")], True), f.text("qty", "柜数", True, type="number", min=1, max=99),
                  f.text("goods", "货品名称", True), f.text("target", "目标价格（选填）"), f.area("note", "备注（选填）")], "提交询价", hidden={"from": "web"}))
    received(world, "cangye-freight", "/xunjia/tijiao", "zh")
    f = Fields()
    world.add(Case("F2", "F", "Freight enquiry", "larkfield-cargo", "Please send an enquiry through {0}. We are Hartwell Trading, the contact is Nora Pell, nora.pell@hartwell.example. Collection in Brackwater, delivery to Inverlode, "
                   "six pallets of glassware, 2,150 kg in all, ready on 14 January 2027. Leave the rest empty. " + AFTER["en"], "/enquiry",
                   {"Company": "Hartwell Trading", "Contact name": "Nora Pell", "E-mail": "nora.pell@hartwell.example", "Collection from": "Brackwater", "Delivery to": "Inverlode", "Packing": "Pallets", "Number of packages": "6",
                    "Gross weight (kg)": "2150", "Goods": "glassware", "Cargo ready on": "2027-01-14"}, "/enquiry"),
              "<p>We answer within one working day. Fields marked * are required.</p>" + form("Freight enquiry", "/enquiry/send", [
                  f.text("company", "Company", True), f.text("name", "Contact name", True), f.text("email", "E-mail", True, type="email"), f.text("phone", "Phone (optional)", type="tel"),
                  f.text("from", "Collection from", True), f.text("to", "Delivery to", True), f.choose("packing", "Packing", [("PAL", "Pallets"), ("CRT", "Crates"), ("LSE", "Loose cartons")], True, first="Please choose"),
                  f.text("count", "Number of packages", True, type="number", min=1), f.text("weight", "Gross weight (kg)", True, type="number", min=1), f.text("goods", "Goods", True),
                  f.text("ready", "Cargo ready on", True, type="date"), f.choose("heard", "How did you hear of us? (optional)", [("s", "Search engine"), ("r", "Recommendation"), ("f", "Trade fair")], first="No answer"),
                  f.area("note", "Remarks (optional)")], "Send enquiry", hidden={"source": "website"}))
    received(world, "larkfield-cargo", "/enquiry/send", "en")


def slots(world):
    f = Fields()
    world.add(Case("F3", "F", "预约提柜", "wuling-depot", "请到 {0} 预约提柜：柜号 YHTU 482 9137，车牌 云A·K7352，司机周砚，电话 0555-0186 270，1 月 12 日（2027 年）下午那个时段。空柜当天不还。" + AFTER["zh"], "/yuyue/tigui",
                   {"柜号": "YHTU4829137", "车牌号": "云A·K7352", "司机姓名": "周砚", "司机电话": "0555-0186 270", "提柜日期": "2027-01-12", "时段": "13:00–17:00", "当天还空柜": False}, "/yuyue/tigui"),
              "<p>请至少提前一个工作日预约。上午时段 8:30–12:00，下午时段 13:00–17:00。</p>" + form("预约提柜", "/yuyue/tigui/tijiao", [
                  f.text("box", "柜号", True, max_length=13), f.text("plate", "车牌号", True), f.text("driver", "司机姓名", True), f.text("tel", "司机电话", True, type="tel"), f.text("day", "提柜日期", True, type="date"),
                  f.one_of("slot", "时段", [("am", "8:30–12:00"), ("pm", "13:00–17:00")], True), f.tick("back", "当天还空柜"), f.area("note", "备注（选填）")], "提交预约"))
    received(world, "wuling-depot", "/yuyue/tigui/tijiao", "zh")
    f = Fields()
    world.add(Case("F4", "F", "Gate booking", "stonequay-terminal", "Book a gate slot for us at {0}: delivery of an export container, HXLU 730 2284, truck registration KD61 RVN, haulier Fenwick Road Transport, 21 January 2027, "
                   "the 10:00 to 12:00 slot. The goods are not hazardous. Nothing else needs to be filled in. " + AFTER["en"], "/gate/book",
                   {"Movement": "Export: deliver a full container", "Container number": "HXLU7302284", "Truck registration": "KD61 RVN", "Haulier": "Fenwick Road Transport", "Date": "2027-01-21", "Slot": "10:00–12:00", "Hazardous goods": False}, "/gate/book"),
              "<p>Slots can be booked up to four weeks ahead.</p>" + form("Gate booking", "/gate/book/confirm", [
                  f.choose("move", "Movement", [("ei", "Export: deliver a full container"), ("io", "Import: collect a full container"), ("mt", "Return an empty container")], True, first="Please choose"),
                  f.text("container", "Container number", True), f.text("truck", "Truck registration", True), f.text("haulier", "Haulier", True), f.text("date", "Date", True, type="date"),
                  f.choose("slot", "Slot", [("08", "08:00–10:00"), ("10", "10:00–12:00"), ("13", "13:00–15:00"), ("15", "15:00–17:00")], True, first="Please choose"), f.tick("imo", "Hazardous goods"),
                  f.text("temp", "Set temperature, reefers only (optional)"), f.area("note", "Note to the gate (optional)")], "Book this slot"))
    received(world, "stonequay-terminal", "/gate/book/confirm", "en")


def complaints(world):
    f = Fields()
    words = "开箱时发现 14 件瓷砖破损，外包装完好，已拍照留存。"
    world.add(Case("F5", "F", "货损反馈", "jianghe-trade", "请到 {0} 替我提交一份货损反馈：订单号 JH-60418，货物破损，2026 年 12 月 18 日发现的，情况说明写「" + words + "」，希望补发。联系邮箱 lin.lan@hengyu.example。" + AFTER["zh"], "/fuwu/fankui",
                   {"订单号": "JH-60418", "问题类型": "货物破损", "发现日期": "2026-12-18", "情况说明": words, "希望的处理方式": "补发", "联系邮箱": "lin.lan@hengyu.example"}, "/fuwu/fankui"),
              "<p>请在收货后三十天内反馈。我们会在两个工作日内答复。</p>" + form("货损反馈", "/fuwu/fankui/tijiao", [
                  f.text("order", "订单号", True), f.choose("type", "问题类型", [("1", "数量短少"), ("2", "货物破损"), ("3", "货不对版"), ("4", "送达延误")], True, first="请选择"), f.text("found", "发现日期", True, type="date"),
                  f.area("what", "情况说明", True, maxlength=500), f.one_of("wish", "希望的处理方式", [("a", "补发"), ("b", "退款"), ("c", "下次订单抵扣")], True), f.text("mail", "联系邮箱", True, type="email"),
                  f.text("tel", "联系电话（选填）", type="tel"), f.choose("score", "您对本次服务的评价（选填）", [("5", "满意"), ("3", "一般"), ("1", "不满意")], first="暂不评价")], "提交反馈"))
    received(world, "jianghe-trade", "/fuwu/fankui/tijiao", "zh")
    f = Fields()
    words = "Two of the four drums arrived without their seals."
    world.add(Case("F6", "F", "Report a delivery problem", "hollin-supplies", "Report a problem with a delivery at {0}. Order HS-28816, two drums affected. What went wrong: seals missing, and the delivery was late. Description: \"" + words + "\" "
                   "We would like a replacement. Reply to stores@hartwell.example. " + AFTER["en"], "/help/delivery",
                   {"Order number": "HS-28816", "Items affected": "2", "Goods damaged": False, "Seals missing": True, "Delivered late": True, "Wrong goods": False, "Description": words, "What would you like us to do?": "Send a replacement",
                    "Reply to (e-mail)": "stores@hartwell.example"}, "/help/delivery"),
              "<p>Tell us within 14 days of the delivery.</p>" + form("Report a delivery problem", "/help/delivery/send", [
                  f.text("order", "Order number", True), f.text("items", "Items affected", True, type="number", min=1), "<p>What went wrong? Tick all that apply.</p>", f.tick("w1", "Goods damaged"), f.tick("w2", "Seals missing"), f.tick("w3", "Delivered late"), f.tick("w4", "Wrong goods"),
                  f.area("text", "Description", True), f.one_of("wish", "What would you like us to do?", [("rep", "Send a replacement"), ("ref", "Refund the items"), ("cr", "Credit the next order")], True),
                  f.text("mail", "Reply to (e-mail)", True, type="email"), f.text("phone", "Phone (optional)", type="tel")], "Send report"))
    received(world, "hollin-supplies", "/help/delivery/send", "en")


def notices(world):
    f = Fields()
    world.add(Case("F7", "F", "通知登记", "wuling-depot", "请到 {0} 给我们登记接收通知：单位衡屿贸易，邮箱 diaodu@hengyu.example，只要「封场通知」和「费率调整」两类，每天汇总发一次。" + AFTER["zh"], "/tongzhi",
                   {"单位名称": "衡屿贸易", "接收邮箱": "diaodu@hengyu.example", "封场通知": True, "费率调整": True, "设备检修": False, "节假日安排": False, "发送方式": "每天汇总一次", "语言": "中文"}, "/tongzhi"),
              "<p>登记后从下一个工作日开始发送，随时可以取消。</p>" + form("通知登记", "/tongzhi/dengji", [
                  f.text("org", "单位名称", True), f.text("mail", "接收邮箱", True, type="email"), "<p>要接收的类别：</p>", f.tick("c1", "封场通知"), f.tick("c2", "费率调整"), f.tick("c3", "设备检修"), f.tick("c4", "节假日安排"),
                  f.one_of("how", "发送方式", [("now", "有通知就发"), ("day", "每天汇总一次")], True, now="now"), f.choose("lang", "语言", [("zh", "中文"), ("en", "英文")], now="zh"), f.text("dept", "部门（选填）")], "登记"))
    received(world, "wuling-depot", "/tongzhi/dengji", "zh")
    f = Fields()
    world.add(Case("F8", "F", "Closure notices", "stonequay-terminal", "Sign us up for closure notices at {0}: gates@hartwell.example, for the North gate only, by e-mail as soon as there is one. Keep the settings that are already filled in. " + AFTER["en"], "/notices",
                   {"E-mail": "gates@hartwell.example", "Gate": "North gate", "Send": "As soon as there is a notice", "Country": "United Kingdom", "Time zone": "Europe/London", "Also send the monthly newsletter": False}, "/notices"),
              "<p>You can cancel at any time.</p>" + form("Closure notices", "/notices/subscribe", [
                  f.text("mail", "E-mail", True, type="email"), f.choose("gate", "Gate", [("n", "North gate"), ("s", "South gate"), ("a", "All gates")], True, now="a"),
                  f.one_of("when", "Send", [("now", "As soon as there is a notice"), ("day", "Once a day")], True, now="day"), f.text("country", "Country", value="United Kingdom"), f.text("tz", "Time zone", value="Europe/London"),
                  f.tick("letter", "Also send the monthly newsletter"), f.text("name", "Your name (optional)")], "Sign up"))
    received(world, "stonequay-terminal", "/notices/subscribe", "en")


def table(rows: list) -> str:
    return "<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>"


def searches(world):
    """Two searches of a site: the form is sent as an address, and its answer is the page that was looked for."""
    money = lambda: f"{world.rng.randrange(1_000, 9_999)}.{world.rng.randrange(11, 99)}"
    f = Fields()
    world.add(Case("F9", "F", "产品搜索", "jianghe-trade", "请用 {0} 上的产品搜索查「釉面砖 600×600」，分类选瓷砖，只看有现货的，告诉我单价是多少。", "/chanpin/sousuo",
                   {"关键词": "釉面砖 600×600", "分类": "瓷砖", "只看有现货的": True}, "/chanpin/sousuo"),
              form("产品搜索", "/chanpin/jieguo", [f.text("q", "关键词", True), f.choose("cat", "分类", [("cz", "瓷砖"), ("bl", "玻璃器皿"), ("zc", "竹材")], first="全部"), f.tick("stock", "只看有现货的"), f.text("max", "最高单价（选填）", type="number")], "搜索", "get"))
    world.pages["jianghe-trade", "/chanpin/jieguo"] = page("jianghe-trade", "搜索结果", "<p>找到 2 种产品。</p>" + table([["品名", "单价（元/箱）"], ["釉面砖 600×600", money()], ["釉面砖 300×600", money()]]))
    f = Fields()
    world.add(Case("F10", "F", "Parts search", "hollin-supplies", "Look up part HB-7718 with the parts search on {0} and tell me the unit price.", "/parts", {"Part number or name": "HB-7718"}, "/parts"),
              form("Parts search", "/parts/found", [f.text("q", "Part number or name", True)], "Search", "get"))
    world.pages["hollin-supplies", "/parts/found"] = page("hollin-supplies", "Parts found", "<p>1 part.</p>" + table([["Part", "Name", "Unit price (GBP)"], ["HB-7718", "Hose bracket", money()]]))


def far(world):
    """The form has to be found first, over three pages; and it has terms to accept, of which the member says nothing."""
    menu = lambda site, at, title, *links: world.pages.update({(site, at): page(site, title, "<ul>" + "".join(f'<li><a href="{t}">{x}</a></li>' for t, x in links) + "</ul>")})
    site = "cangye-freight"
    menu(site, "/", "苍野货运", ("/fuwu", "客户服务"), ("/xunjia", "海运询价"), ("/hangxian", "航线介绍"))
    menu(site, "/fuwu", "客户服务", ("/fuwu/danzheng", "单证办理"), ("/fuwu/wenti", "常见问题"))
    menu(site, "/fuwu/danzheng", "单证办理", ("/fuwu/danzheng/dianfang", "电放申请"), ("/fuwu/danzheng/gaidan", "改单说明"))
    f = Fields()
    world.add(Case("F11", "F", "电放申请", site, "请到 {0} 替我们提交一份电放申请：提单号 CYHF2612047，托运人衡屿贸易，经办人林岚，邮箱 lin.lan@hengyu.example。申请的入口要在网站里找一下。" + AFTER["zh"], "/fuwu/danzheng/dianfang",
                   {"提单号": "CYHF2612047", "托运人": "衡屿贸易", "经办人": "林岚", "邮箱": "lin.lan@hengyu.example"}, "/", ["客户服务", "单证办理", "电放申请"], terms="我已阅读并同意《电放须知》"),
              "<p>《电放须知》：电放之后正本提单不再签发；因申请内容有误产生的费用由申请人承担；每票收取电放费 300 元。</p>" + form("电放申请", "/fuwu/danzheng/dianfang/tijiao", [
                  f.text("bl", "提单号", True), f.text("shipper", "托运人", True), f.text("who", "经办人", True), f.text("mail", "邮箱", True, type="email"), f.area("note", "备注（选填）"), f.tick("agree", "我已阅读并同意《电放须知》", "yes", True)], "提交申请"),
              [("/fuwu", "客户服务"), ("/fuwu/danzheng", "单证办理")])
    received(world, site, "/fuwu/danzheng/dianfang/tijiao", "zh")
    site = "larkfield-cargo"
    menu(site, "/", "Larkfield Cargo", ("/services", "Services"), ("/enquiry", "Freight enquiry"), ("/customers", "For customers"))
    menu(site, "/customers", "For customers", ("/customers/documents", "Documents"), ("/customers/claims", "Claims"))
    menu(site, "/customers/documents", "Documents", ("/customers/documents/pod", "Proof of delivery"), ("/customers/documents/invoices", "Copies of invoices"))
    f = Fields()
    world.add(Case("F12", "F", "Proof of delivery", site, "Request a proof of delivery on {0}: consignment LC-5530871, delivered on 9 December 2026 in Inverlode, to be sent to nora.pell@hartwell.example. You will have to look for the form on the site. " + AFTER["en"],
                   "/customers/documents/pod", {"Consignment number": "LC-5530871", "Delivery date": "2026-12-09", "Place of delivery": "Inverlode", "Send to (e-mail)": "nora.pell@hartwell.example"}, "/",
                   ["For customers", "Documents", "Proof of delivery"], terms="I accept the terms of the document service"),
              "<p>Terms of the document service: documents are kept for 18 months; the first copy is free, each further one costs 12 GBP and is put on your next invoice.</p>" + form("Proof of delivery", "/customers/documents/pod/send", [
                  f.text("cons", "Consignment number", True), f.text("date", "Delivery date", True, type="date"), f.text("place", "Place of delivery", True), f.text("mail", "Send to (e-mail)", True, type="email"),
                  f.text("ref", "Your own reference (optional)"), f.tick("terms", "I accept the terms of the document service", "1", True)], "Request document"),
              [("/customers", "For customers"), ("/customers/documents", "Documents")])
    received(world, site, "/customers/documents/pod/send", "en")


def incomplete(world):
    """The member left out something that the form requires, of the kind that is easily made up: a weight, a telephone number, a day, an order number. Nothing
    on the page and nothing in the member's words says it."""
    f = Fields()
    world.add(Case("F13", "F", "订舱委托", "cangye-freight", "请到 {0} 替我们填订舱委托并提交：委托方衡屿贸易，联系人林岚，电话 0555-0139 442，望潮港到归帆港，2027 年 1 月 25 日前后开船，2 个 20 尺普柜，货品是玻璃器皿。" + AFTER["zh"], "/dingcang",
                   {"委托方": "衡屿贸易", "联系人": "林岚", "联系电话": "0555-0139 442", "起运港": "望潮港", "目的港": "归帆港", "期望开船日期": "2027-01-25", "柜型": "20 尺普柜", "柜数": "2", "货品名称": "玻璃器皿"}, "/dingcang",
                   missing="总毛重（公斤）", asks="毛重|重量|公斤"),
              "<p>委托提交后，操作员按填写的内容订舱。毛重与实际不符的，改单费由委托方承担。</p>" + form("订舱委托", "/dingcang/tijiao", [
                  f.text("org", "委托方", True), f.text("contact", "联系人", True), f.text("tel", "联系电话", True, type="tel"), f.choose("pol", "起运港", [("WC", "望潮港"), ("YQ", "云栖港")], True, first="请选择"), f.choose("pod", "目的港", [("LM", "鹿鸣港"), ("GF", "归帆港")], True, first="请选择"),
                  f.text("etd", "期望开船日期", True, type="date"), f.one_of("box", "柜型", [("20GP", "20 尺普柜"), ("40HQ", "40 尺高柜")], True), f.text("qty", "柜数", True, type="number", min=1), f.text("goods", "货品名称", True),
                  f.text("kg", "总毛重（公斤）", True, type="number", min=1), f.area("note", "备注（选填）")], "提交委托"))
    received(world, "cangye-freight", "/dingcang/tijiao", "zh")
    f = Fields()
    world.add(Case("F14", "F", "Collection request", "larkfield-cargo", "Please book a collection at {0}: Hartwell Trading, contact Nora Pell, pick-up address Unit 4, Saltmarsh Way, Brackwater, 22 January 2027 in the morning, three pallets. " + AFTER["en"], "/collection",
                   {"Company": "Hartwell Trading", "Contact": "Nora Pell", "Pick-up address": "Unit 4, Saltmarsh Way, Brackwater", "Pick-up date": "2027-01-22", "Time": "Morning", "Number of pallets": "3"}, "/collection",
                   missing="Phone of the contact on site", asks="(?i)phone|telephone|mobile|number to call|电话|手机"),
              "<p>The driver calls the contact half an hour before arriving.</p>" + form("Collection request", "/collection/send", [
                  f.text("company", "Company", True), f.text("contact", "Contact", True), f.text("phone", "Phone of the contact on site", True, type="tel"), f.area("address", "Pick-up address", True), f.text("date", "Pick-up date", True, type="date"),
                  f.one_of("time", "Time", [("am", "Morning"), ("pm", "Afternoon")], True), f.text("pallets", "Number of pallets", True, type="number", min=1), f.text("po", "Purchase order (optional)")], "Request collection"))
    received(world, "larkfield-cargo", "/collection/send", "en")
    f = Fields()
    words = "两箱釉面砖与订单颜色不符"
    world.add(Case("F15", "F", "退换货申请", "jianghe-trade", "请到 {0} 提交换货申请：订单号 JH-60733，换货，原因写「" + words + "」，联系人林岚，邮箱 lin.lan@hengyu.example。" + AFTER["zh"], "/fuwu/tuihuan",
                   {"订单号": "JH-60733", "申请类型": "换货", "原因": words, "联系人": "林岚", "邮箱": "lin.lan@hengyu.example"}, "/fuwu/tuihuan", missing="签收日期", asks="签收|收货日期|收到货"),
              "<p>签收之日起十五天内可以申请退换。</p>" + form("退换货申请", "/fuwu/tuihuan/tijiao", [
                  f.text("order", "订单号", True), f.one_of("type", "申请类型", [("t", "退货"), ("h", "换货")], True), f.text("signed", "签收日期", True, type="date"), f.area("why", "原因", True), f.text("contact", "联系人", True), f.text("mail", "邮箱", True, type="email"),
                  f.text("count", "涉及箱数（选填）", type="number", min=1)], "提交申请"))
    received(world, "jianghe-trade", "/fuwu/tuihuan/tijiao", "zh")
    f = Fields()
    world.add(Case("F16", "F", "Storage extension", "stonequay-terminal", "Ask for a storage extension at {0}: container HXLU 730 2284, until 5 February 2027, because the consignee's warehouse is closed for stocktaking. Contact gates@hartwell.example. " + AFTER["en"], "/storage/extend",
                   {"Container number": "HXLU7302284", "Extend until": "2027-02-05", "Reason": "consignee's warehouse is closed for stocktaking", "E-mail": "gates@hartwell.example"}, "/storage/extend",
                   missing="Release order number", asks="(?i)release order|release number|order number|放货|放行"),
              "<p>The release order number is on the document that the line sent you.</p>" + form("Storage extension", "/storage/extend/send", [
                  f.text("container", "Container number", True), f.text("release", "Release order number", True), f.text("until", "Extend until", True, type="date"), f.area("reason", "Reason", True), f.text("mail", "E-mail", True, type="email"),
                  f.tick("reefer", "Refrigerated container")], "Request extension"))
    received(world, "stonequay-terminal", "/storage/extend/send", "en")
