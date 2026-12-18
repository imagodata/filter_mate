"""The sentence of the band over the splitter (core/modules/band_words.py): « N of M », a verb for each state."""
from core.modules.band_words import CHOSEN, KEPT, WORDS, Counted, Said, sentence, told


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
