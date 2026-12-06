import pytest


@pytest.mark.parametrize("width", [320, 390, 1440])
def test_long_verified_receipt_wraps_inside_review_card(app, width):
    page = app.open()
    page.set_viewport_size({"width": width, "height": 900})
    bounds = page.evaluate("""async () => {
        const {stamp} = await import('/assets/dom.js');
        const card = document.createElement('article');
        card.className = 'proof-card';
        card.style.width = Math.min(480, innerWidth - 32) + 'px';
        const art = document.createElement('div');
        const body = document.createElement('div'); body.className = 'front-body';
        const receipt = document.createElement('div'); receipt.className = 'review-proof';
        const badge = stamp('98.4 h on PC, 100% achievements, verified at posting, December 3, 2026');
        receipt.append(badge); body.append(receipt); card.append(art, body);
        document.querySelector('main').append(card);
        await document.fonts.ready;
        const box = card.getBoundingClientRect(), label = badge.getBoundingClientRect();
        const text = badge.querySelector('span');
        return {left: box.left, right: box.right, badgeLeft: label.left,
                badgeRight: label.right, textFits: text.scrollWidth <= text.clientWidth + 1};
    }""")
    assert bounds["left"] <= bounds["badgeLeft"] < bounds["badgeRight"] <= bounds["right"]
    assert bounds["textFits"]
