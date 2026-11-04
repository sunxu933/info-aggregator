"""政策结构化字段抽取的测试。

规则抽取器（``app/services/policy/fields.py``）的每条规则都对应一个真实
样本 —— 这些样本来自政策域的真实标题/正文。
"""
from datetime import date

import pytest

from app.services.policy.fields import (
    extract_authority,
    extract_doc_number,
    extract_doc_type,
    extract_effective_date,
    extract_policy_fields,
    extract_region,
)


@pytest.mark.unit
class TestDocNumber:
    """文号：机关代字 + 〔年份〕 + 序号 + 号。"""

    def test_full_form(self) -> None:
        number, authority = extract_doc_number("建督撤字〔2026〕279号")
        assert number == "建督撤字〔2026〕279号"
        assert authority == "建督撤字"

    def test_half_width_brackets(self) -> None:
        number, _ = extract_doc_number("住保售[2026]077号")
        assert number == "住保售[2026]077号"

    def test_bare_form(self) -> None:
        number, authority = extract_doc_number("〔2026〕279号")
        assert number == "〔2026〕279号"
        assert authority is None

    def test_from_content(self) -> None:
        """标题里没有时，从正文抬头的《文件名》（文号）里取。"""
        number, authority = extract_doc_number(
            "关于印发管理办法的通知",
            "《天津市新建商品房预售资金监管办法》（津政办规〔2021〕11号）\n各区…",
        )
        assert number == "津政办规〔2021〕11号"
        assert authority == "津政办规"

    def test_own_number_wins_over_citation(self) -> None:
        """正文里引用别的文件时，本文件自己的文号优先。

        "根据《国务院办公厅关于xxx的通知》（国办发〔2021〕22号）" 是引用，
        "现印发《本市管理办法》（京建规〔2026〕5号）" 才是本文件 —— 用发文
        机关（北京市住建委 → 京/建）校准，而不是取第一个。
        """
        number, _ = extract_doc_number(
            "北京市住房和城乡建设委员会关于印发本市管理办法的通知",
            "根据《国务院办公厅关于xxx的通知》（国办发〔2021〕22号）的要求，"
            "现印发《本市管理办法》（京建规〔2026〕5号）。",
            authority="北京市住房和城乡建设委员会",
        )
        assert number == "京建规〔2026〕5号"

    def test_doc_number_prefers_the_owning_bureau(self) -> None:
        """引用与本文文号都出现时，靠发文机关校准挑出本文的。

        公文的文号在**抬头**（"京建发〔2026〕460号 各有关单位："），引用
        别的文件在正文里，而政府网站的正文页大多不带落款文号 —— 所以不能
        按位置取，要靠机关代字与机构名的共同字来校准。
        """
        body = (
            "京建发〔2026〕460号 各有关单位：\n"
            "为贯彻落实《住房城乡建设部 自然资源部 金融监管总局关于完善商品"
            "住房销售制度的通知》（建房规〔2026〕3号），现提出如下意见。"
        )
        number, _ = extract_doc_number(
            "北京市住房和城乡建设委员会等4部门关于发布本市贯彻落实"
            "《关于完善商品住房销售制度的通知》的实施意见",
            body,
        )
        assert number == "京建发〔2026〕460号"

    def test_no_number(self) -> None:
        assert extract_doc_number("关于印发管理办法的通知") == (None, None)


@pytest.mark.unit
class TestDocType:
    """文种：长词优先。"""

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            # 公文种类优先："管理办法"是被引文件的名称，文种是"通知"
            ("关于印发管理办法的通知", "通知"),
            ("关于印发管理办法的公告", "公告"),
            ("关于印发《实施细则》的通知", "通知"),
            # 末尾优先：中间的文种词是被引文件名或过程词
            ("关于印发《广州市加快电网建设规定（修订稿）》意见的公告", "公告"),
            ("住房城乡建设部关于印发《历史文化名城保护传承十五五规划》的通知", "通知"),
            # 标题里的破折号是日期区间，不能当站点分隔符切掉"的通知"
            (
                "住房城乡建设部办公厅等关于印发《城镇供热“温暖工程”三年行动"
                "方案（2026—2028年）》的通知",
                "通知",
            ),
            # 裸"意见"也是文种
            ("中共中央办公厅 国务院办公厅关于推动科技创新的意见", "意见"),
            # 站点后缀要先去掉
            ("上海优化房地产政策措施_政策解读_上海市房屋管理局", "解读"),
            # 没有公文类文种
            ("住房租赁条例", "条例"),
            ("北京市住宅项目物业服务企业综合评价管理办法（试行）", "管理办法"),
            ("关于推进老旧街区厂区改造提升的指导意见", "意见"),
            ("存量时代：房地产高质量发展的新起点", None),
            ("广州市2026年第二批配售型保障性住房申请家庭选房顺序已摇号确定", None),
        ],
    )
    def test_doc_type(self, title: str, expected: str | None) -> None:
        assert extract_doc_type(title) == expected


@pytest.mark.unit
class TestAuthority:
    """发布机构：标题里第一个动作词之前的那一段。"""

    def test_city_bureau(self) -> None:
        authority = extract_authority(
            "北京市住房和城乡建设委员会等4部门关于发布本市贯彻落实"
            "《关于完善商品住房销售制度的通知》的实施意见"
        )
        assert authority == "北京市住房和城乡建设委员会等4部门"

    def test_multiple_agencies(self) -> None:
        authority = extract_authority(
            "住房城乡建设部 中国人民银行关于印发《房地产从业机构反洗钱工作管理办法》的通知"
        )
        assert authority == "住房城乡建设部 中国人民银行"

    def test_leading_noise_is_stripped(self) -> None:
        """标题前缀里的噪声要去掉，而且必须像个机构名。"""
        # "一图读懂|" 后面没有机构名 -> 抽不出机构（而不是抽成"关于"）
        assert extract_authority("一图读懂|关于在全市开展建设工程电子文件应用的通知") is None
        # 标题以"关于"开头 -> 动作词前面没有机构名
        assert extract_authority("关于印发《江苏省建筑施工特种作业人员管理办法》的通知") is None
        # 正常形态
        assert (
            extract_authority("北京市住房和城乡建设委员会关于发布本市政策的实施意见")
            == "北京市住房和城乡建设委员会"
        )

    def test_no_action_word(self) -> None:
        assert extract_authority("存量时代：房地产高质量发展的新起点") is None


@pytest.mark.unit
class TestRegion:
    """地区：行政区/城市名。"""

    def test_city(self) -> None:
        assert extract_region("广州市住房和城乡建设局") == "广州"

    def test_municipality(self) -> None:
        assert extract_region("北京市住房和城乡建设委员会") == "北京"

    def test_longer_match_wins(self) -> None:
        """'海南' 与 '海口' —— 长名优先。"""
        assert extract_region("海口市住房和城乡建设局") == "海口"

    def test_not_found(self) -> None:
        assert extract_region("住房城乡建设部办公厅") is None


@pytest.mark.unit
class TestEffectiveDate:
    """生效日期：自X年X月X日起施行。"""

    def test_standard(self) -> None:
        content = "本办法自2026年3月1日起施行。"
        assert extract_effective_date(content) == date(2026, 3, 1)

    def test_not_found(self) -> None:
        assert extract_effective_date("本办法自发布之日起施行。") is None


@pytest.mark.unit
class TestExtractPolicyFields:
    """整体抽取。"""

    def test_full_document(self) -> None:
        fields = extract_policy_fields(
            "天津市新建商品房预售资金监管办法",
            "《天津市新建商品房预售资金监管办法》（津政办规〔2021〕11号）\n"
            "本办法自2021年6月1日起施行。",
            "天津市住建委-规范性文件",
        )
        assert fields.doc_number == "津政办规〔2021〕11号"
        assert fields.doc_type == "办法"
        assert fields.region == "天津"
        assert fields.effective_date == date(2021, 6, 1)
        assert fields.issuing_authority  # 至少有一个机构

    def test_source_name_is_fallback_authority(self) -> None:
        """纯文号标题抽不出机构名时，用信源名兜底。

        机关代字（"建督撤字"）不是机构名（没有局/委/部这类特征词），
        所以不用它当机构 —— 信源名更可读。
        """
        fields = extract_policy_fields(
            "建督撤字〔2026〕279号", None, "住房城乡建设部"
        )
        assert fields.doc_number == "建督撤字〔2026〕279号"
        assert fields.issuing_authority == "住房城乡建设部"

    def test_empty_input_is_empty(self) -> None:
        fields = extract_policy_fields("", None, None)
        assert fields.is_empty is True

    def test_to_dict_is_json_safe(self) -> None:
        fields = extract_policy_fields("关于印发管理办法的通知")
        payload = fields.to_dict()
        assert payload["effective_date"] is None
        assert payload["doc_type"] == "通知"
