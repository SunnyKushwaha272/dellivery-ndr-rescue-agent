from agent.safety import mask_for_llm


def test_masks_phone_and_pincode():
    masked = mask_for_llm('Call 9876543210, pincode 560038')
    assert '9876543210' not in masked
    assert '560038' not in masked


def test_masks_address_fragment():
    masked = mask_for_llm('Address: Flat 302, Shanti Apartments, Sector 21, pincode 560038')
    assert 'Shanti Apartments' not in masked
    assert '560038' not in masked
