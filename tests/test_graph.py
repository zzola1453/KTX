import json
import sys
from pathlib import Path

from app.generation.chat import ChatService
from app.graph.expander import GraphExpander, mention_line
from app.graph.extract import extract_concepts
from app.graph.store import ConceptGraph, Link, build_links, is_heading, norm
from app.schemas import Chunk

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from eval_multihop import judge  # noqa: E402


def chunk(sec: str, text: str = "본문", org: str = "공통", title: str = "t") -> Chunk:
    return Chunk(chunk_id=f"d:{sec}:0", doc_id="d", source_file="d.pdf", page_start=1, page_end=1,
                 section_no=sec, section_title=title, section_path=f"2장 > {sec} {title}", org=org, text=text)


class ScriptedLLM:
    model = "fake"

    def __init__(self, json_reply: str, answer: str = "답 [1][2]"):
        self.json_reply = json_reply
        self.answer = answer
        self.calls: list[list[dict]] = []

    def chat(self, messages, format=None):
        self.calls.append(messages)
        return self.json_reply if format is not None else self.answer


SITUATION = chunk("2.4.4.7", "지장 지점의 전후 양방향에 제1종 방호를 하여야 한다.", org="서울교통공사", title="인접선로 지장")
KINDS = chunk("2.4.4.1", "(1) 제1종 방호 ... 200m 이상", org="서울교통공사", title="열차 방호의 종류")
KORAIL = chunk("2.4.2.1", "(1) 열차방호장치 방호", org="한국철도공사", title="열차 방호의 종류")
CHUNKS = [SITUATION, KINDS, KORAIL]


def test_norm_ignores_spacing_and_parenthesized_abbreviation():
    assert norm("열차 방호 장치") == norm("열차방호장치")
    assert norm("승강장 안전문(PSD)") == norm("승강장안전문")


def test_heading_means_title_or_item_head_not_an_instruction():
    assert is_heading("제1종 방호", KINDS)  # "(1) 제1종 방호 ..." 항목 머리
    assert is_heading("열차 방호", KINDS)  # 제목
    assert not is_heading("제1종 방호", SITUATION)  # 문장 속에서 하라고 지시만 함
    operated = chunk("2.7.6.7", "4) ‘차상 PSD 조작반’을 ‘수동’ 위치로 선택한다.")
    assert not is_heading("차상 PSD 조작반", operated)  # 줄 머리에 있어도 "~을" 이 붙으면 조작 지시


def test_links_mentioning_chunk_to_explaining_chunk_within_compatible_org():
    extracted = {
        SITUATION.chunk_id: {"defines": ["제1종 방호"]},  # LLM이 잘못 뽑아도 항목 머리가 아니라 버려진다
        KINDS.chunk_id: {"defines": ["제1종 방호"]},
        KORAIL.chunk_id: {"defines": ["열차방호장치 방호"]},
    }
    links, defines = build_links(CHUNKS + [chunk("2.3.3.3", "즉시 열차방호장치 방호를 하고", title="허가증 미휴대")], extracted)
    assert {(ln.src, ln.concept, ln.dst) for ln in links} == {
        (SITUATION.chunk_id, "제1종 방호", KINDS.chunk_id),
        ("d:2.3.3.3:0", "열차방호장치 방호", KORAIL.chunk_id),  # 공통 섹션은 기관 섹션과 이어진다
    }
    assert SITUATION.chunk_id not in defines


def test_concept_found_everywhere_is_not_linked():
    many = [chunk(f"9.{i}", "제1종 방호를 한다") for i in range(25)]
    links, _ = build_links([KINDS, *many], {KINDS.chunk_id: {"defines": ["제1종 방호"]}})
    assert links == []


def test_condition_prefix_is_dropped_so_short_mentions_match():
    howto = chunk("2.7.3.3", "(1) 축전지 전압 수시 확인", title="장시간 정전 시 축전지 방전 방지 조치")
    caller = chunk("2.7.3.4", "6) 축전지 방전 방지 조치")
    links, _ = build_links([howto, caller], {howto.chunk_id: {"defines": ["장시간 정전 시 축전지 방전 방지 조치"]}})
    assert [(ln.src, ln.dst, ln.concept) for ln in links] == [(caller.chunk_id, howto.chunk_id, "축전지 방전 방지 조치")]


def test_graph_round_trips_through_json(tmp_path):
    g = ConceptGraph([Link(SITUATION.chunk_id, KINDS.chunk_id, "제1종 방호")], {KINDS.chunk_id: ["제1종 방호"]})
    g.save(tmp_path / "graph.json")
    loaded = ConceptGraph.load(tmp_path / "graph.json")
    assert loaded.out_links(SITUATION.chunk_id) == g.links and loaded.defines == g.defines


def test_extract_keeps_only_defines_and_returns_none_on_bad_json():
    reply = json.dumps({"defines": ["제1종 방호", " 제1종 방호 ", 3], "requires": ["단락용 동선"]})
    assert extract_concepts(ScriptedLLM(reply), KINDS) == {"defines": ["제1종 방호"]}
    assert extract_concepts(ScriptedLLM("not json"), KINDS) is None


def expander(reply: str) -> GraphExpander:
    graph = ConceptGraph([Link(SITUATION.chunk_id, KINDS.chunk_id, "제1종 방호")])
    return GraphExpander(graph, CHUNKS, ScriptedLLM(reply))


def test_expander_appends_the_explaining_section_with_a_note():
    ex = expander(json.dumps({"ids": [1]}))
    hits, notes = ex.expand("방호는 어떻게 해?", [(SITUATION, 0.03)])
    assert [c.section_no for c, _ in hits] == ["2.4.4.7", "2.4.4.1"]
    assert notes == {KINDS.chunk_id: "[1]의 '제1종 방호' 설명"}
    assert "제1종 방호를 하여야 한다" in ex.llm.calls[0][-1]["content"]  # 후보에 근거 문장을 함께 보여 준다
    assert ex.last == [{"from": "2.4.4.7", "concept": "제1종 방호", "to": "2.4.4.1"}]


def test_expander_keeps_hits_when_nothing_is_picked_or_output_is_bad():
    for reply in (json.dumps({"ids": []}), json.dumps({"ids": [9, "x"]}), "not json"):
        ex = expander(reply)
        assert ex.expand("q", [(SITUATION, 0.03)]) == ([(SITUATION, 0.03)], {})
    assert ex.stats["parse_fail"] == 1


def test_expander_skips_llm_when_target_is_already_in_evidence():
    ex = expander(json.dumps({"ids": [1]}))
    hits = [(SITUATION, 0.03), (KINDS, 0.02)]
    assert ex.expand("q", hits) == (hits, {})
    assert ex.llm.calls == [] and ex.stats["calls"] == 0


def test_mention_line_finds_the_sentence_despite_spacing():
    assert mention_line("앞줄\n즉시 열차방호장치 방호를 한다\n뒷줄", "열차 방호 장치") == "즉시 열차방호장치 방호를 한다"
    assert mention_line("본문", "없는 말") == ""


def test_service_tells_the_answer_step_what_the_added_evidence_explains():
    class Retr:
        def retrieve(self, *a, **k):
            return [(SITUATION, 0.03)]

    ex = expander(json.dumps({"ids": [1]}))
    svc = ChatService(Retr(), ex.llm, expander=ex)
    _, _, hits, _ = svc.answer("서울교통공사 인접선로 지장 시 방호 방법은?")
    assert [c.section_no for c, _ in hits] == ["2.4.4.7", "2.4.4.1"]
    assert "— [1]의 '제1종 방호' 설명" in ex.llm.calls[-1][-1]["content"]


def test_trace_records_each_step_for_the_debug_page():
    class Retr:
        def retrieve(self, query, rt, top_k=None, mode="hybrid", trace=None):
            trace.append({"query": query, "dense": [], "bm25": [], "fused": []})
            return [(SITUATION, 0.03)]

    ex = expander(json.dumps({"ids": [1]}))
    ex.llm.answer = "제1종 방호를 합니다 [1]. 200m 이상 [2]"
    svc = ChatService(Retr(), ex.llm, expander=ex)
    t = svc.trace("서울교통공사 인접선로 지장 시 방호 방법은?")
    assert t["route"]["kind"] == "manual" and t["rewrite_status"] == "off"
    assert [r["query"] for r in t["retrieval"]] == [t["queries"][0]]
    assert t["graph"]["status"] == "added"
    assert t["graph"]["candidates"][0]["concept"] == "제1종 방호"
    assert t["graph"]["candidates"][0]["mention"].startswith("지장 지점의")
    assert [e["section_no"] for e in t["evidence"]] == ["2.4.4.7", "2.4.4.1"]
    assert t["evidence"][1]["note"] == "[1]의 '제1종 방호' 설명"
    assert t["cited_refs"] == [1, 2] and t["found"] is True
    assert {"rewrite", "retrieve", "graph", "answer", "total"} <= set(t["timings"])


def test_trace_can_turn_the_graph_off_and_skip_generation():
    class Retr:
        def retrieve(self, *a, **k):
            return [(SITUATION, 0.03)]

    ex = expander(json.dumps({"ids": [1]}))
    svc = ChatService(Retr(), ex.llm, expander=ex)
    t = svc.trace("서울교통공사 인접선로 지장 시 방호 방법은?", use_graph=False, generate=False)
    assert t["graph"]["status"] == "skipped" and ex.llm.calls == []
    assert t["answer"] is None and [e["section_no"] for e in t["evidence"]] == ["2.4.4.7"]
    assert svc.sessions.get(t["session_id"]) == []  # 답을 안 만들었으면 이력에도 남기지 않는다


def test_multihop_judge_requires_every_hop_to_be_cited():
    item = {"hops": [["2.4.4.7"], ["2.4.4.1"]], "ok": [], "must": ["제1종", "200m"], "forbid": []}
    hits = [(SITUATION, 0.03), (KINDS, 0.0)]
    assert judge(item, "제1종 방호를 합니다 [1]. 200m 이상 지점에 현시합니다 [2].", hits)["pass"]
    one_sided = judge(item, "제1종 방호를 합니다. 200m 이상 [1].", hits)
    assert not one_sided["hops_cited"] and not one_sided["pass"] and one_sided["hops_in_evidence"]
