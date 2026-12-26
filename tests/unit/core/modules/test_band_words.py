"""The sentence of the band over the splitter (core/modules/band_words.py): « N of M », a verb for each state."""
from core.modules.band_words import CHOSEN, KEPT, REST, WORDS, Counted, Said, aspect, brief, each, first, sentence, told


def test_nothing_is_said_of_no_layer():
    assert told(CHOSEN, []) == Said() and told(KEPT, ()) == Said()
    assert sentence(Said()) == "" and not Said().filtered


def test_what_waits_for_filter_is_chosen_of_what_the_layer_shows():
    said = told(CHOSEN, [Counted("L", "places", "24", "48")])
    assert sentence(said) == "24 of 48 places chosen" and not said.filtered


def test_what_a_filter_leaves_is_kept_of_what_the_layer_has():
    said = told(KEPT, [Counted("L", "places", "57", "300")], filtered=True)
    assert sentence(said) == "57 of 300 places kept" and said.filtered
    assert not told(KEPT, [Counted("L", "places", "57", "300")]).filtered, "said by who read the layers"


def test_a_filter_is_told_of_layers_that_are_not_counted_too():
    said = told(KEPT, [], filtered=True)
    assert said == Said("", (), True) and sentence(said) == "", "a point cloud: no number, and a filter to remove"
    assert sentence(told("", [Counted("L", "places", "300")])) == "300 places", "counted, and kept from nothing"


def test_a_translation_that_lost_a_brace_is_said_in_english():
    said = told(KEPT, [Counted("L", "places", "57", "300")])
    assert sentence(said, lambda text: "{count} {layers} gardés") == "57 of 300 places kept"
    assert sentence(said, lambda text: "{count} {layer gardés") == "57 of 300 places kept"


def test_a_total_unknown_is_not_said():
    assert sentence(told(CHOSEN, [Counted("L", "places", "24")])) == "24 places chosen"
    assert sentence(told(KEPT, [Counted("R", "relief", "12.0 %")])) == "12.0 % relief kept"


def test_the_verb_is_said_once_on_the_first_layer():
    said = told(KEPT, [Counted("L", "places", "57", "300"), Counted("T", "trees", "46", "800"), Counted("V", "visits", "7")])
    assert sentence(said) == "57 of 300 places kept · 46 of 800 trees · 7 visits"


def test_a_translation_orders_the_words_as_its_language_does():
    french = {"{count} of {total} {layer} kept": "{count} {layer} gardés sur {total}",
              "{count} of {total} {layer}": "{count} {layer} sur {total}"}
    said = told(KEPT, [Counted("L", "lieux", "57", "300"), Counted("T", "arbres", "46", "800")])
    assert sentence(said, lambda text: french.get(text, text)) == "57 lieux gardés sur 300 · 46 arbres sur 800"


def test_every_sentence_names_its_layer_and_its_count():
    for (_state, with_total), words in WORDS.items():
        assert "{count}" in words and "{layer}" in words and ("{total}" in words) == with_total


def test_three_aspects_the_choice_that_waits_first():
    """Chosen by the user on 18/12/2026: grey at rest, the selection colour while a choice waits, blue once filtered."""
    places = [Counted("L", "places", "57", "300")]
    assert aspect(Said()) == REST
    assert aspect(told(CHOSEN, places, waiting=True)) == CHOSEN
    assert aspect(told(KEPT, places, filtered=True)) == KEPT
    assert aspect(told(KEPT, [], filtered=True)) == KEPT, "a point cloud filtered, nothing counted"
    assert aspect(told(CHOSEN, places, filtered=True, waiting=True)) == CHOSEN, "a choice over a filter goes first"
    assert aspect(told(KEPT, places, filtered=True, waiting=True)) == CHOSEN, \
        "a choice over a filter that selects nothing countable (a raster) waits all the same"
    assert aspect(told("", [], waiting=True)) == CHOSEN, "a choice on a raster waits, with nothing to count yet"
    assert aspect(told("", places)) == REST, "counted, and kept from nothing"


def test_a_layer_another_panel_filtered_names_it():
    """Chosen by the user on 18/12/2026: a layer filtered elsewhere is said, with who filtered it when it is a panel."""
    said = told(KEPT, [Counted("L", "places", "57", "300"), Counted("T", "trees", "46", "800", by=("Walk",))],
                filtered=True)
    assert sentence(said) == "57 of 300 places kept · 46 of 800 trees by « Walk »"
    french = {"{count} of {total} {layer}": "{count} {layer} sur {total}", "{said} by « {panel} »": "{said} par « {panel} »",
              "{count} of {total} {layer} kept": "{count} {layer} gardés sur {total}"}
    assert sentence(said, lambda text: french.get(text, text)) == (
        "57 places gardés sur 300 · 46 trees sur 800 par « Walk »")
    for lost in ("{said} par « {panneau} »", "{said} par", "{said.x} « {panel} »"):  # a field lost or mangled
        assert sentence(said, lambda text: {"{said} by « {panel} »": lost}.get(text, text)).endswith(
            "46 of 800 trees by « Walk »"), lost


def test_a_block_whose_layers_another_block_filtered_alone_is_grey_and_names_it():
    """Decided on 20/12/2026: the band of a block of the panels window is blue for a filter of its own; a layer only
    another block filtered is said with its name, in grey; one both filtered names the other « also », in blue."""
    places = [Counted("L", "places", "57", "300", by=("Sites",), held=True)]
    theirs = told(KEPT, places, filtered=True, theirs=True)
    assert theirs.theirs and aspect(theirs) == REST and sentence(theirs) == "57 of 300 places kept by « Sites »"
    assert aspect(told(KEPT, places, filtered=True, waiting=True, theirs=True)) == CHOSEN, "a choice waits over it"
    assert not told(KEPT, places, theirs=True).theirs, "nothing filtered: nobody's filter"
    both = told(KEPT, [places[0]._replace(also=True)], filtered=True)
    assert aspect(both) == KEPT and sentence(both) == "57 of 300 places kept, also by « Sites »"
    french = {"{said}, also by « {panel} »": "{said}, aussi par « {panel} »",
              "{count} of {total} {layer} kept": "{count} {layer} gardés sur {total}"}
    assert sentence(both, lambda text: french.get(text, text)) == "57 places gardés sur 300, aussi par « Sites »"


def test_the_first_layer_then_each_with_its_verb():
    said = told(KEPT, [Counted("L", "places", "57", "300", held=True), Counted("T", "trees", "46", "800", held=True)],
                filtered=True)
    assert sentence(first(said)) == "57 of 300 places kept" and first(said).filtered
    assert [sentence(one) for one in each(said)] == ["57 of 300 places kept", "46 of 800 trees kept"]


def test_a_layer_of_the_list_whose_filter_went_elsewhere_is_not_said_kept():
    said = told(KEPT, [Counted("L", "places", "57", "300", held=True), Counted("T", "trees", "46", "800")],
                filtered=True)
    assert [sentence(one) for one in each(said)] == ["57 of 300 places kept", "46 of 800 trees"]
    waits = told(CHOSEN, [Counted("L", "places", "57", "300"), Counted("T", "trees", "46", "800", held=True)])
    assert [sentence(one) for one in each(waits)] == ["57 of 300 places chosen", "46 of 800 trees chosen"]


def test_the_brief_sentence_says_the_first_layer_without_its_total():
    """« 29 shops chosen » where « 29 of 48 shops chosen » does not fit (20/12/2026)."""
    said = told(CHOSEN, [Counted("L", "shops", "29", "48"), Counted("T", "trees", "24", "48")])
    assert sentence(brief(said)) == "29 shops chosen"
    by = told(KEPT, [Counted("L", "shops", "29", "48", by=("Walk",), held=True)], filtered=True)
    assert sentence(brief(by)) == "29 shops kept by « Walk »" and brief(by).filtered
    assert sentence(brief(Said())) == ""
    assert sentence(brief(said, verb=False)) == "29 shops" and sentence(brief(by, verb=False)) == "29 shops by « Walk »"


# --- what the head of a block of the panels window makes of its band (23/12/2026) -----------------------------------

def test_a_block_with_nothing_to_say_shows_its_title_alone():
    from core.modules.band_words import QUIET, head
    assert head(Said()) == QUIET
    assert head(told("", [Counted("L", "places", "300")])) == QUIET  # counted, kept from nothing


def test_a_choice_a_filter_of_its_own_or_a_relation_to_set_show_the_band():
    from core.modules.band_words import SHOWN, head
    assert head(Said(), chosen=True) == SHOWN  # a criterion, whatever it selects
    assert head(Said(), relation=True) == SHOWN  # its relation and its distance are set there, at rest too
    assert head(told(CHOSEN, [Counted("L", "places", "24", "48")])) == SHOWN
    assert head(Said(waiting=True)) == SHOWN  # a choice that selects nothing countable (a raster)
    assert head(told(KEPT, [Counted("L", "places", "57", "300", held=True)], filtered=True)) == SHOWN
    assert head(told(KEPT, [], filtered=True)) == SHOWN  # a point cloud it filtered: no number, a filter to remove
    also = told(KEPT, [Counted("L", "places", "12", "48", by=("Mixed",), held=True, also=True)], filtered=True)
    assert head(also) == SHOWN  # filtered by it and by others: its own band, blue


def test_the_filter_of_other_blocks_alone_is_named_beside_the_title():
    from core.modules.band_words import SHOWN, THEIRS, by_words, filtered_by, head
    theirs = told(KEPT, [Counted("L", "places", "12", "48", by=("Filters", "Mixed"), held=True),
                         Counted("T", "trees", "7", "90", by=("Mixed",), held=True), Counted("V", "visits", "5")],
                  filtered=True, theirs=True)
    assert head(theirs) == THEIRS and filtered_by(theirs) == "Filters, Mixed"  # each once, in their order
    assert by_words(theirs) == "filtered by « Filters, Mixed »"
    assert sentence(theirs) == ("12 of 48 places kept by « Filters, Mixed » · 7 of 90 trees by « Mixed » · 5 visits")
    assert by_words(theirs, lambda text: "filtré par « {panel} »") == "filtré par « Filters, Mixed »"
    assert by_words(theirs, lambda text: "filtré par {panels}") == "filtered by « Filters, Mixed »"  # a field lost
    # a choice made over their filter waits for Filter: its band, to see and to take back the choice
    assert head(theirs._replace(waiting=True)) == SHOWN and head(theirs, chosen=True) == SHOWN
    # nobody named (nothing counted: a point cloud, a service): the band says the filter, with its « Unfilter »
    unnamed = told(KEPT, [], filtered=True, theirs=True)
    assert unnamed.theirs and filtered_by(unnamed) == "" and head(unnamed) == SHOWN


def test_a_panel_whose_name_has_a_comma_is_one_panel():
    """The names were joined, then cut at each « , »: « Shops, 2026 » named beside « 2026 » lost its second half."""
    from core.modules.band_words import by_words, filtered_by
    theirs = told(KEPT, [Counted("L", "places", "12", "48", by=("Shops, 2026",), held=True),
                         Counted("T", "trees", "7", "90", by=("2026", "Shops, 2026"), held=True)],
                  filtered=True, theirs=True)
    assert filtered_by(theirs) == "Shops, 2026, 2026" and by_words(theirs) == "filtered by « Shops, 2026, 2026 »"
    assert sentence(theirs) == ("12 of 48 places kept by « Shops, 2026 » · 7 of 90 trees by « 2026, Shops, 2026 »")
