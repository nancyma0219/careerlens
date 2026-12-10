"""Location filter against wording copied from real postings."""
from location import Where, location_ok, from_text, read_places

NYC = Where(scope='city', value='New York')
def test_city_reads_every_listed_place():
    assert location_ok('New York, NY', NYC) and location_ok('Hybrid - New York, NY', NYC)
    assert location_ok('Chicago, US Remote, SF, NYC, Seattle', NYC)          # Stripe-style list
    assert location_ok('New York, New York, United States; San Francisco, California, United States', NYC)
    assert location_ok('Brooklyn', NYC) and location_ok('NYC', Where(scope='city', value='nyc'))
    assert not location_ok('San Francisco, CA', NYC) and not location_ok('Remote - US', NYC)
    assert not location_ok('York, PA', NYC)
def test_remote_is_opt_in_and_must_be_us_or_unspecified():
    w = Where(scope='city', value='New York', remote=True)
    assert location_ok('Remote - US', w) and location_ok('Remote', w) and location_ok('US Remote', w)
    assert not location_ok('Remote - Canada', w) and not location_ok('London, UK', w)
    assert location_ok('Remote (US)', Where(scope='remote')) and not location_ok('New York, NY', Where(scope='remote'))
def test_state_and_country():
    ny = Where(scope='state', value='NY')
    assert location_ok('Albany, NY', ny) and location_ok('NYC', ny) and not location_ok('Jersey City, NJ', Where(scope='state', value='CT'))
    ca = Where(scope='state', value='California')
    assert location_ok('Palo Alto', ca) and location_ok('South San Francisco HQ', ca) and not location_ok('Washington, DC', Where(scope='state', value='WA'))
    us = Where(scope='country')
    assert location_ok('Austin, TX', us) and location_ok('United States', us) and not location_ok('Toronto, Canada', us) and not location_ok('Berlin', us)
    assert location_ok('Toronto, Canada', Where())                           # any
def test_lowercase_words_are_not_state_codes():
    assert read_places('Remote in or near Boston')['states'] == {'MA'}
def test_legacy_text_input():
    assert from_text('New York').scope == 'city' and from_text('NY').scope == 'state' and from_text('Remote').scope == 'remote'
    assert from_text('').scope == 'any' and from_text('USA').scope == 'country'
