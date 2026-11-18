#!/usr/bin/env python3
"""Hermetic tests for generic create->render relationship discovery (no network).

The derivation that must be site-/framework-agnostic: from Agent 1's observed links (object-detail URLs
carrying real values), recover the render TEMPLATE + its prerequisites, and match a write contract to it
by collection noun with the prerequisite mapped onto the contract's own field by stem. The live create+
readback validation is covered by the reach-validator tests; here we pin the structural logic."""
from tooling import render_discovery as RD
from tooling import contract_discovery as CD


def _art(links):
    return {"observations": [{"controls": [{"kind": "link", "target": t} for t in links]}]}


def test_noun_is_the_last_collection_word_not_the_section_prefix():
    assert RD._noun("/jotter/article?id=5") == "article"        # not the 'jotter' section
    assert RD._noun("/admin/Article/addPost.html") == "article"  # not the 'addPost' action
    assert RD._noun("/api/admin/content/article") == "article"   # structural prefixes dropped
    assert RD._noun("/index/product/8.html") == "product"        # numeric id segment skipped
    assert RD._noun("/shop/item/7") == "item"


def test_templates_query_id_path_param_and_prerequisites():
    surfs = RD.observed_render_surfaces(_art([
        "http://h/jotter/article?id=5",                 # query id, no prereq
        "http://h/index/Article/info.html?cate=5&id=12",# query id + prerequisite (cate)
        "http://h/blog/post/42",                        # path-param id
        "http://h/shop/item/7?variant=red",             # path-param id + prereq
    ]))
    by = {s.noun: s for s in surfs}
    assert by["article"].template == "/jotter/article?id={id}" or \
           by["article"].template == "/index/Article/info.html?cate=5&id={id}"
    assert by["post"].template == "/blog/post/{id}"
    assert by["item"].template == "/shop/item/{id}?variant=red"
    assert by["item"].prereq_params == {"variant": "red"}


def test_a_list_or_home_page_is_not_an_item_detail_surface():
    # no id-like param and no numeric segment -> not a render surface for ONE object
    surfs = RD.observed_render_surfaces(_art(["http://h/index", "http://h/news.html", "http://h/about"]))
    assert surfs == []


def test_candidate_maps_prerequisite_onto_the_write_field_by_stem():
    surfs = RD.observed_render_surfaces(_art(["http://h/index/Article/info.html?cate=5&id=12"]))
    c = CD.Contract("POST", "/admin/Article/addPost.html",
                    ["cate_id", "title", "content", "sort", "status"], source="x")
    cands = RD.candidates_for(c, surfs)
    assert cands and cands[0].surface.template == "/index/Article/info.html?cate=5&id={id}"
    assert cands[0].overrides == {"cate_id": "5"}          # render `cate`=5 -> write `cate_id`=5 (learned)


def test_candidate_matches_across_structure_without_tuning():
    # the SAME code, a different app shape (SPA query-id route, no prerequisite)
    surfs = RD.observed_render_surfaces(_art(["http://h/jotter/article?id=5", "http://h/jotter/article?id=9"]))
    c = CD.Contract("POST", "/api/admin/content/article",
                    ["id", "articleTitle", "articleContentHtml"], source="js")
    cands = RD.candidates_for(c, surfs)
    assert cands and cands[0].surface.template == "/jotter/article?id={id}"


def test_noun_mismatch_yields_no_candidate():
    surfs = RD.observed_render_surfaces(_art(["http://h/shop/item/7"]))
    c = CD.Contract("POST", "/api/article", ["title", "content"], source="js")
    assert RD.candidates_for(c, surfs) == []
