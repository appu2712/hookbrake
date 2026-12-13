from shop.shipping import shipping_cost

import pytest

def test_shipping_0():
    assert shipping_cost(1, 'domestic') == round(4.0 + 1.5 * (1), 2)

def test_shipping_1():
    assert shipping_cost(2, 'domestic') == round(4.0 + 1.5 * (2), 2)

def test_shipping_2():
    assert shipping_cost(3, 'domestic') == round(4.0 + 1.5 * (3), 2)

def test_shipping_3():
    assert shipping_cost(4, 'domestic') == round(4.0 + 1.5 * (4), 2)

def test_shipping_4():
    assert shipping_cost(5, 'domestic') == round(4.0 + 1.5 * (5), 2)

def test_shipping_5():
    assert shipping_cost(6, 'domestic') == round(4.0 + 1.5 * (6), 2)

def test_shipping_6():
    assert shipping_cost(7, 'domestic') == round(4.0 + 1.5 * (7), 2)

def test_shipping_7():
    assert shipping_cost(8, 'domestic') == round(4.0 + 1.5 * (8), 2)

def test_shipping_8():
    assert shipping_cost(1, 'domestic') == round(4.0 + 1.5 * (1), 2)

def test_shipping_9():
    assert shipping_cost(2, 'domestic') == round(4.0 + 1.5 * (2), 2)

def test_shipping_10():
    assert shipping_cost(3, 'domestic') == round(4.0 + 1.5 * (3), 2)

def test_shipping_11():
    assert shipping_cost(4, 'domestic') == round(4.0 + 1.5 * (4), 2)

def test_shipping_12():
    assert shipping_cost(5, 'domestic') == round(4.0 + 1.5 * (5), 2)

def test_shipping_13():
    assert shipping_cost(6, 'domestic') == round(4.0 + 1.5 * (6), 2)

def test_shipping_14():
    assert shipping_cost(7, 'domestic') == round(4.0 + 1.5 * (7), 2)

def test_shipping_15():
    assert shipping_cost(8, 'domestic') == round(4.0 + 1.5 * (8), 2)

def test_shipping_16():
    assert shipping_cost(1, 'domestic') == round(4.0 + 1.5 * (1), 2)

def test_shipping_17():
    assert shipping_cost(2, 'domestic') == round(4.0 + 1.5 * (2), 2)

def test_shipping_18():
    assert shipping_cost(3, 'domestic') == round(4.0 + 1.5 * (3), 2)

def test_shipping_19():
    assert shipping_cost(4, 'domestic') == round(4.0 + 1.5 * (4), 2)

def test_shipping_20():
    assert shipping_cost(5, 'domestic') == round(4.0 + 1.5 * (5), 2)

def test_shipping_21():
    assert shipping_cost(6, 'domestic') == round(4.0 + 1.5 * (6), 2)

def test_shipping_22():
    assert shipping_cost(7, 'domestic') == round(4.0 + 1.5 * (7), 2)

def test_shipping_23():
    assert shipping_cost(8, 'domestic') == round(4.0 + 1.5 * (8), 2)

def test_shipping_24():
    assert shipping_cost(1, 'domestic') == round(4.0 + 1.5 * (1), 2)

def test_shipping_25():
    assert shipping_cost(2, 'domestic') == round(4.0 + 1.5 * (2), 2)

def test_shipping_26():
    assert shipping_cost(3, 'domestic') == round(4.0 + 1.5 * (3), 2)

def test_shipping_27():
    assert shipping_cost(4, 'domestic') == round(4.0 + 1.5 * (4), 2)

def test_shipping_28():
    assert shipping_cost(5, 'domestic') == round(4.0 + 1.5 * (5), 2)

def test_shipping_29():
    assert shipping_cost(6, 'domestic') == round(4.0 + 1.5 * (6), 2)

def test_shipping_30():
    assert shipping_cost(7, 'domestic') == round(4.0 + 1.5 * (7), 2)

def test_shipping_31():
    assert shipping_cost(8, 'domestic') == round(4.0 + 1.5 * (8), 2)

def test_shipping_32():
    assert shipping_cost(1, 'domestic') == round(4.0 + 1.5 * (1), 2)

def test_shipping_33():
    assert shipping_cost(2, 'domestic') == round(4.0 + 1.5 * (2), 2)

def test_shipping_34():
    assert shipping_cost(3, 'domestic') == round(4.0 + 1.5 * (3), 2)

def test_shipping_35():
    assert shipping_cost(4, 'domestic') == round(4.0 + 1.5 * (4), 2)

def test_shipping_36():
    assert shipping_cost(5, 'domestic') == round(4.0 + 1.5 * (5), 2)

def test_shipping_37():
    assert shipping_cost(6, 'domestic') == round(4.0 + 1.5 * (6), 2)

def test_shipping_38():
    assert shipping_cost(7, 'domestic') == round(4.0 + 1.5 * (7), 2)

def test_shipping_39():
    assert shipping_cost(8, 'domestic') == round(4.0 + 1.5 * (8), 2)

def test_free_0():
    assert shipping_cost(11, 'row') == 0.0

def test_free_1():
    assert shipping_cost(12, 'row') == 0.0

def test_free_2():
    assert shipping_cost(13, 'row') == 0.0

def test_free_3():
    assert shipping_cost(14, 'row') == 0.0

def test_free_4():
    assert shipping_cost(15, 'row') == 0.0

def test_free_5():
    assert shipping_cost(16, 'row') == 0.0

def test_free_6():
    assert shipping_cost(17, 'row') == 0.0

def test_free_7():
    assert shipping_cost(18, 'row') == 0.0

def test_free_8():
    assert shipping_cost(19, 'row') == 0.0

def test_free_9():
    assert shipping_cost(20, 'row') == 0.0
