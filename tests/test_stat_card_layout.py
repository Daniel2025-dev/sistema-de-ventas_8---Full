from flet_utils import stat_card


def test_stat_card_keeps_value_on_one_line():
    card = stat_card("Ventas totales", "$34.900", "payments_outlined", "secondary")

    value = card.content.controls[1].controls[1]

    assert value.value == "$34.900"
    assert value.no_wrap is True
    assert value.max_lines == 1
    assert value.tooltip == "$34.900"
