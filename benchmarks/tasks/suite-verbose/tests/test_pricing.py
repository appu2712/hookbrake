from shop.pricing import line_total, apply_discount

import pytest

def test_line_total_0():
    assert line_total(1, 2.5) == round(1 * 2.5, 2)

def test_line_total_1():
    assert line_total(2, 2.5) == round(2 * 2.5, 2)

def test_line_total_2():
    assert line_total(3, 2.5) == round(3 * 2.5, 2)

def test_line_total_3():
    assert line_total(4, 2.5) == round(4 * 2.5, 2)

def test_line_total_4():
    assert line_total(5, 2.5) == round(5 * 2.5, 2)

def test_line_total_5():
    assert line_total(6, 2.5) == round(6 * 2.5, 2)

def test_line_total_6():
    assert line_total(7, 2.5) == round(7 * 2.5, 2)

def test_line_total_7():
    assert line_total(8, 2.5) == round(8 * 2.5, 2)

def test_line_total_8():
    assert line_total(9, 2.5) == round(9 * 2.5, 2)

def test_line_total_9():
    assert line_total(10, 2.5) == round(10 * 2.5, 2)

def test_line_total_10():
    assert line_total(11, 2.5) == round(11 * 2.5, 2)

def test_line_total_11():
    assert line_total(12, 2.5) == round(12 * 2.5, 2)

def test_line_total_12():
    assert line_total(13, 2.5) == round(13 * 2.5, 2)

def test_line_total_13():
    assert line_total(14, 2.5) == round(14 * 2.5, 2)

def test_line_total_14():
    assert line_total(15, 2.5) == round(15 * 2.5, 2)

def test_line_total_15():
    assert line_total(16, 2.5) == round(16 * 2.5, 2)

def test_line_total_16():
    assert line_total(17, 2.5) == round(17 * 2.5, 2)

def test_line_total_17():
    assert line_total(18, 2.5) == round(18 * 2.5, 2)

def test_line_total_18():
    assert line_total(19, 2.5) == round(19 * 2.5, 2)

def test_line_total_19():
    assert line_total(20, 2.5) == round(20 * 2.5, 2)

def test_line_total_20():
    assert line_total(21, 2.5) == round(21 * 2.5, 2)

def test_line_total_21():
    assert line_total(22, 2.5) == round(22 * 2.5, 2)

def test_line_total_22():
    assert line_total(23, 2.5) == round(23 * 2.5, 2)

def test_line_total_23():
    assert line_total(24, 2.5) == round(24 * 2.5, 2)

def test_line_total_24():
    assert line_total(25, 2.5) == round(25 * 2.5, 2)

def test_line_total_25():
    assert line_total(26, 2.5) == round(26 * 2.5, 2)

def test_line_total_26():
    assert line_total(27, 2.5) == round(27 * 2.5, 2)

def test_line_total_27():
    assert line_total(28, 2.5) == round(28 * 2.5, 2)

def test_line_total_28():
    assert line_total(29, 2.5) == round(29 * 2.5, 2)

def test_line_total_29():
    assert line_total(30, 2.5) == round(30 * 2.5, 2)

def test_line_total_30():
    assert line_total(31, 2.5) == round(31 * 2.5, 2)

def test_line_total_31():
    assert line_total(32, 2.5) == round(32 * 2.5, 2)

def test_line_total_32():
    assert line_total(33, 2.5) == round(33 * 2.5, 2)

def test_line_total_33():
    assert line_total(34, 2.5) == round(34 * 2.5, 2)

def test_line_total_34():
    assert line_total(35, 2.5) == round(35 * 2.5, 2)

def test_line_total_35():
    assert line_total(36, 2.5) == round(36 * 2.5, 2)

def test_line_total_36():
    assert line_total(37, 2.5) == round(37 * 2.5, 2)

def test_line_total_37():
    assert line_total(38, 2.5) == round(38 * 2.5, 2)

def test_line_total_38():
    assert line_total(39, 2.5) == round(39 * 2.5, 2)

def test_line_total_39():
    assert line_total(40, 2.5) == round(40 * 2.5, 2)

def test_line_total_40():
    assert line_total(41, 2.5) == round(41 * 2.5, 2)

def test_line_total_41():
    assert line_total(42, 2.5) == round(42 * 2.5, 2)

def test_line_total_42():
    assert line_total(43, 2.5) == round(43 * 2.5, 2)

def test_line_total_43():
    assert line_total(44, 2.5) == round(44 * 2.5, 2)

def test_line_total_44():
    assert line_total(45, 2.5) == round(45 * 2.5, 2)

def test_line_total_45():
    assert line_total(46, 2.5) == round(46 * 2.5, 2)

def test_line_total_46():
    assert line_total(47, 2.5) == round(47 * 2.5, 2)

def test_line_total_47():
    assert line_total(48, 2.5) == round(48 * 2.5, 2)

def test_line_total_48():
    assert line_total(49, 2.5) == round(49 * 2.5, 2)

def test_line_total_49():
    assert line_total(50, 2.5) == round(50 * 2.5, 2)

def test_discount_0():
    assert apply_discount(100.0 + 0, 10) == round((100.0 + 0) * 0.9, 2)

def test_discount_1():
    assert apply_discount(100.0 + 1, 10) == round((100.0 + 1) * 0.9, 2)

def test_discount_2():
    assert apply_discount(100.0 + 2, 10) == round((100.0 + 2) * 0.9, 2)

def test_discount_3():
    assert apply_discount(100.0 + 3, 10) == round((100.0 + 3) * 0.9, 2)

def test_discount_4():
    assert apply_discount(100.0 + 4, 10) == round((100.0 + 4) * 0.9, 2)

def test_discount_5():
    assert apply_discount(100.0 + 5, 10) == round((100.0 + 5) * 0.9, 2)

def test_discount_6():
    assert apply_discount(100.0 + 6, 10) == round((100.0 + 6) * 0.9, 2)

def test_discount_7():
    assert apply_discount(100.0 + 7, 10) == round((100.0 + 7) * 0.9, 2)

def test_discount_8():
    assert apply_discount(100.0 + 8, 10) == round((100.0 + 8) * 0.9, 2)

def test_discount_9():
    assert apply_discount(100.0 + 9, 10) == round((100.0 + 9) * 0.9, 2)

def test_discount_10():
    assert apply_discount(100.0 + 10, 10) == round((100.0 + 10) * 0.9, 2)

def test_discount_11():
    assert apply_discount(100.0 + 11, 10) == round((100.0 + 11) * 0.9, 2)

def test_discount_12():
    assert apply_discount(100.0 + 12, 10) == round((100.0 + 12) * 0.9, 2)

def test_discount_13():
    assert apply_discount(100.0 + 13, 10) == round((100.0 + 13) * 0.9, 2)

def test_discount_14():
    assert apply_discount(100.0 + 14, 10) == round((100.0 + 14) * 0.9, 2)

def test_discount_15():
    assert apply_discount(100.0 + 15, 10) == round((100.0 + 15) * 0.9, 2)

def test_discount_16():
    assert apply_discount(100.0 + 16, 10) == round((100.0 + 16) * 0.9, 2)

def test_discount_17():
    assert apply_discount(100.0 + 17, 10) == round((100.0 + 17) * 0.9, 2)

def test_discount_18():
    assert apply_discount(100.0 + 18, 10) == round((100.0 + 18) * 0.9, 2)

def test_discount_19():
    assert apply_discount(100.0 + 19, 10) == round((100.0 + 19) * 0.9, 2)

def test_discount_20():
    assert apply_discount(100.0 + 20, 10) == round((100.0 + 20) * 0.9, 2)

def test_discount_21():
    assert apply_discount(100.0 + 21, 10) == round((100.0 + 21) * 0.9, 2)

def test_discount_22():
    assert apply_discount(100.0 + 22, 10) == round((100.0 + 22) * 0.9, 2)

def test_discount_23():
    assert apply_discount(100.0 + 23, 10) == round((100.0 + 23) * 0.9, 2)

def test_discount_24():
    assert apply_discount(100.0 + 24, 10) == round((100.0 + 24) * 0.9, 2)

def test_discount_25():
    assert apply_discount(100.0 + 25, 10) == round((100.0 + 25) * 0.9, 2)

def test_discount_26():
    assert apply_discount(100.0 + 26, 10) == round((100.0 + 26) * 0.9, 2)

def test_discount_27():
    assert apply_discount(100.0 + 27, 10) == round((100.0 + 27) * 0.9, 2)

def test_discount_28():
    assert apply_discount(100.0 + 28, 10) == round((100.0 + 28) * 0.9, 2)

def test_discount_29():
    assert apply_discount(100.0 + 29, 10) == round((100.0 + 29) * 0.9, 2)

def test_discount_30():
    assert apply_discount(100.0 + 30, 10) == round((100.0 + 30) * 0.9, 2)

def test_discount_31():
    assert apply_discount(100.0 + 31, 10) == round((100.0 + 31) * 0.9, 2)

def test_discount_32():
    assert apply_discount(100.0 + 32, 10) == round((100.0 + 32) * 0.9, 2)

def test_discount_33():
    assert apply_discount(100.0 + 33, 10) == round((100.0 + 33) * 0.9, 2)

def test_discount_34():
    assert apply_discount(100.0 + 34, 10) == round((100.0 + 34) * 0.9, 2)

def test_discount_35():
    assert apply_discount(100.0 + 35, 10) == round((100.0 + 35) * 0.9, 2)

def test_discount_36():
    assert apply_discount(100.0 + 36, 10) == round((100.0 + 36) * 0.9, 2)

def test_discount_37():
    assert apply_discount(100.0 + 37, 10) == round((100.0 + 37) * 0.9, 2)

def test_discount_38():
    assert apply_discount(100.0 + 38, 10) == round((100.0 + 38) * 0.9, 2)

def test_discount_39():
    assert apply_discount(100.0 + 39, 10) == round((100.0 + 39) * 0.9, 2)

def test_discount_40():
    assert apply_discount(100.0 + 40, 10) == round((100.0 + 40) * 0.9, 2)

def test_discount_41():
    assert apply_discount(100.0 + 41, 10) == round((100.0 + 41) * 0.9, 2)

def test_discount_42():
    assert apply_discount(100.0 + 42, 10) == round((100.0 + 42) * 0.9, 2)

def test_discount_43():
    assert apply_discount(100.0 + 43, 10) == round((100.0 + 43) * 0.9, 2)

def test_discount_44():
    assert apply_discount(100.0 + 44, 10) == round((100.0 + 44) * 0.9, 2)

def test_discount_45():
    assert apply_discount(100.0 + 45, 10) == round((100.0 + 45) * 0.9, 2)

def test_discount_46():
    assert apply_discount(100.0 + 46, 10) == round((100.0 + 46) * 0.9, 2)

def test_discount_47():
    assert apply_discount(100.0 + 47, 10) == round((100.0 + 47) * 0.9, 2)

def test_discount_48():
    assert apply_discount(100.0 + 48, 10) == round((100.0 + 48) * 0.9, 2)

def test_discount_49():
    assert apply_discount(100.0 + 49, 10) == round((100.0 + 49) * 0.9, 2)
