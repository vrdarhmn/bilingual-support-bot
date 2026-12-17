"""The offline demo model against 262 customer questions.

Each case is a chat (one or more customer messages) and what the last reply may be: the
id of the policy section it must quote, or ASK (a clarifying question), NOINFO (says it
doesn't know), NEED (asks for the order number and phone digits), PERSON (hands the chat
to a person), ORDER (looked up a verified order), PRODUCTS (showed product cards), BAG
(showed the bag) or NOTSOLD (said the shop doesn't make that). A reply that quotes a section not in
the list fails, even if it also matches something else: a wrong answer is worse than "I
don't know".

The questions are in English, Urdu and Roman Urdu, with typos, follow-ups and
off-topic questions. Two blocks at the end were written blind (before any rule was
changed for them) to check that fixes carry over to questions the rules never saw.
"""

from __future__ import annotations

import pytest

from support_bot.demo_model import DemoBackend
from support_bot.demo_stylist import S
from support_bot.policies import load_sections
from support_bot.store import Store
from tests.conftest import collect, reply_text

NOINFO = ("don't have", "couldn't find", "nahi mila", "maloomat nahi", "نہیں ملا", "معلومات نہیں")
NEED = ("order number", "last 4", "آرڈر نمبر", "aakhri 4")

CASES: list[tuple[list[str], list[str]]] = [
    (["How long does delivery take?"], ["shipping#delivery-times"]),
    (["when will i receive my parcel if i order today"], ["shipping#delivery-times", "NEED"]),
    (["How many days to deliver to Peshawar?"], ["shipping#delivery-times"]),
    (["Do you deliver on public holidays?"], ["shipping#delivery-times"]),
    (["How fast is shipping to Karachi?"], ["shipping#delivery-times"]),
    (["delivry kitne din me hoti hai"], ["shipping#delivery-times"]),
    (["Faisalabad mein order kab tak aata hai?"], ["shipping#delivery-times"]),
    (["kya aap Sunday ko deliver karte hain?"], ["shipping#delivery-times"]),
    (["ڈیلیوری میں کتنے دن لگتے ہیں؟"], ["shipping#delivery-times"]),
    (["کراچی میں ڈیلیوری کب تک ہوگی؟"], ["shipping#delivery-times"]),
    (["when do you dispatch orders?"], ["shipping#delivery-times"]),
    (["How much is shipping?"], ["shipping#delivery-charges"]),
    (["Is shipping free?"], ["shipping#delivery-charges"]),
    (["What is the minimum order for free delivery?"], ["shipping#delivery-charges"]),
    (["Do you deliver to Canada?"], ["shipping#delivery-charges"]),
    (["delivery charges kitne hain?"], ["shipping#delivery-charges"]),
    (["free delivery kab milti hai?"], ["shipping#delivery-charges"]),
    (["ڈیلیوری کے پیسے کتنے ہیں؟"], ["shipping#delivery-charges"]),
    (["کیا آپ امریکہ بھیجتے ہیں؟"], ["shipping#delivery-charges"]),
    (["shipping fee for a Rs 1500 order?"], ["shipping#delivery-charges"]),
    (["How can I track my parcel?"], ["shipping#tracking-a-parcel", "NEED"]),
    (["Do you give a tracking number?"], ["shipping#tracking-a-parcel"]),
    (["My tracking isn't updating"], ["shipping#tracking-a-parcel", "NEED"]),
    (["tracking number kahan milega?"], ["shipping#tracking-a-parcel"]),
    (["ٹریکنگ نمبر کیسے ملے گا؟"], ["shipping#tracking-a-parcel"]),
    (["What happens if my parcel is lost?"], ["shipping#late-or-missing-parcels", "NEED"]),
    (["What if the courier loses the parcel?"], ["shipping#late-or-missing-parcels"]),
    (["parcel gum ho jaye to kya hoga?"], ["shipping#late-or-missing-parcels"]),
    (["اگر پارسل گم ہو جائے تو؟"], ["shipping#late-or-missing-parcels"]),
    (["What do you do if a parcel is late?"], ["shipping#late-or-missing-parcels"]),
    (["How many days do I have to return something?"], ["returns#return-window"]),
    (["Can I return an item after I washed it?"], ["returns#return-window"]),
    (["Can I return unstitched fabric if I cut it?"], ["returns#return-window"]),
    (["Do the tags need to be on for a return?"], ["returns#return-window"]),
    (["return kitne din tak ho sakta hai?"], ["returns#return-window"]),
    (["kya dhula hua kapra wapas ho sakta hai?"], ["returns#return-window"]),
    (["واپسی کتنے دن میں ہو سکتی ہے؟"], ["returns#return-window"]),
    (
        ["What is your return policy?"],
        ["returns#return-window", "returns#items-that-cannot-be-returned"],
    ),
    (["retun policy?"], ["returns#return-window", "returns#items-that-cannot-be-returned"]),
    (["Can I return a sale item?"], ["returns#items-that-cannot-be-returned"]),
    (["Are face masks returnable?"], ["returns#items-that-cannot-be-returned"]),
    (["what items can't be returned?"], ["returns#items-that-cannot-be-returned"]),
    (["final sale wali cheez wapas ho sakti hai?"], ["returns#items-that-cannot-be-returned"]),
    (["کیا سیل والی چیز واپس ہو سکتی ہے؟"], ["returns#items-that-cannot-be-returned"]),
    (["How do I return something?"], ["returns#how-to-return-an-item"]),
    (["Do I have to pay for the return pickup?"], ["returns#how-to-return-an-item"]),
    (["Who collects the return parcel?"], ["returns#how-to-return-an-item"]),
    (["return ka tareeqa kya hai?"], ["returns#how-to-return-an-item"]),
    (["واپسی کیسے کروں؟"], ["returns#how-to-return-an-item"]),
    (["When will I get my refund?"], ["returns#refunds"]),
    (["How long do refunds take?"], ["returns#refunds"]),
    (["I paid cash on delivery, how will I get my refund?"], ["returns#refunds"]),
    (["Will my refund go back to my card?"], ["returns#refunds"]),
    (["refund kab tak milega?"], ["returns#refunds"]),
    (["paisay wapas kab milenge?"], ["returns#refunds"]),
    (["ریفنڈ کب ملے گا؟"], ["returns#refunds"]),
    (["refnd kitne din mein?"], ["returns#refunds"]),
    (["The item I got is torn"], ["returns#damaged-or-wrong-items", "NEED"]),
    (["You sent me the wrong colour"], ["returns#damaged-or-wrong-items", "NEED"]),
    (["What if my item arrives damaged?"], ["returns#damaged-or-wrong-items"]),
    (["kapra phata hua aaya hai"], ["returns#damaged-or-wrong-items", "NEED"]),
    (["غلط چیز آئی ہے"], ["returns#damaged-or-wrong-items", "NEED"]),
    (["Can I exchange for a different size?"], ["exchanges#size-exchanges"]),
    (["Is a size exchange free?"], ["exchanges#size-exchanges"]),
    (
        ["Can I exchange a sale item?"],
        ["exchanges#size-exchanges", "returns#items-that-cannot-be-returned"],
    ),
    (["size change ho sakta hai?"], ["exchanges#size-exchanges"]),
    (["کیا سائز بدل سکتے ہیں؟"], ["exchanges#size-exchanges"]),
    (["How much does a second exchange cost?"], ["exchanges#size-exchanges"]),
    (["What size should I get if my chest is 38 inches?"], ["exchanges#size-guide"]),
    (["Do you have XXL?"], ["exchanges#size-guide"]),
    (["What are the measurements for small?"], ["exchanges#size-guide"]),
    (["mera size kya hoga?"], ["exchanges#size-guide"]),
    (["سائز چارٹ دکھائیں"], ["exchanges#size-guide"]),
    (["Which size is XL?"], ["exchanges#size-guide"]),
    (["Do your kurtas run small or big?"], ["exchanges#size-guide"]),
    (["What if my size is out of stock for the exchange?"], ["exchanges#out-of-stock-sizes"]),
    (["exchange ke liye size available nahi hai to?"], ["exchanges#out-of-stock-sizes"]),
    (["What payment methods do you accept?"], ["payments#payment-methods"]),
    (["Can I pay with JazzCash?"], ["payments#payment-methods"]),
    (["Do you accept credit cards?"], ["payments#payment-methods"]),
    (["Is bank transfer available?"], ["payments#payment-methods"]),
    (["What is the COD limit?"], ["payments#payment-methods"]),
    (["payment kaise karun?"], ["payments#payment-methods"]),
    (["کیا ایزی پیسہ سے ادائیگی ہو سکتی ہے؟"], ["payments#payment-methods"]),
    (["Can I pay the courier with my card?"], ["payments#cash-on-delivery"]),
    (["What happens if I refuse a COD parcel?"], ["payments#cash-on-delivery"]),
    (
        ["How does cash on delivery work?"],
        ["payments#cash-on-delivery", "payments#payment-methods"],
    ),
    (["rider ko card se payment ho sakti hai?"], ["payments#cash-on-delivery"]),
    (["My payment went through but no order was placed"], ["payments#payment-problems"]),
    (["Money was taken from my account but the order failed"], ["payments#payment-problems"]),
    (["Will you ask for my PIN?"], ["payments#payment-problems"]),
    (["paise kat gaye lekin order nahi hua"], ["payments#payment-problems"]),
    (["پیسے کٹ گئے لیکن آرڈر نہیں ہوا"], ["payments#payment-problems"]),
    (["How should I wash my lawn kurta?"], ["care#lawn-and-cotton"]),
    (["Will the colour run?"], ["care#lawn-and-cotton"]),
    (["Can I tumble dry cotton?"], ["care#lawn-and-cotton"]),
    (["lawn ko kaise dhoun?"], ["care#lawn-and-cotton"]),
    (["How do I wash a khaddar shawl?"], ["care#khaddar-and-winter-fabrics"]),
    (["Can I put wool in the machine?"], ["care#khaddar-and-winter-fabrics"]),
    (["کھدر کیسے دھوئیں؟"], ["care#khaddar-and-winter-fabrics"]),
    (["How do I clean an embroidered kurta?"], ["care#embroidered-and-chiffon-pieces"]),
    (["Can I steam iron embroidery?"], ["care#embroidered-and-chiffon-pieces"]),
    (["chiffon dupatta ko kaise saaf karein?"], ["care#embroidered-and-chiffon-pieces"]),
    (["What time does support open?"], ["contact#support-hours"]),
    (["Are you open on Sundays?"], ["contact#support-hours"]),
    (["support ka time kya hai?"], ["contact#support-hours"]),
    (["آپ کے اوقات کیا ہیں؟"], ["contact#support-hours"]),
    (["Do you have a store in Karachi?"], ["contact#stores"]),
    (["Can I visit your shop?"], ["contact#stores"]),
    (["aap ki dukaan kahan hai?"], ["contact#stores"]),
    (["کیا آپ کی کوئی دکان ہے؟"], ["contact#stores"]),
    (["What does processing mean?"], ["orders#order-status-meanings"]),
    (["My order says dispatched, what does that mean?"], ["orders#order-status-meanings", "NEED"]),
    (["Can I cancel an order?"], ["orders#cancelling-an-order"]),
    (["Is cancelling free?"], ["orders#cancelling-an-order"]),
    (["order cancel kaise karun?"], ["orders#cancelling-an-order"]),
    (["Can I change my delivery address?"], ["orders#changing-the-delivery-address"]),
    (["address change ho sakta hai?"], ["orders#changing-the-delivery-address"]),
    (["Where do I find my order number?"], ["orders#order-numbers"]),
    (["order number kahan likha hota hai?"], ["orders#order-numbers"]),
    (["آرڈر نمبر کہاں ملے گا؟"], ["orders#order-numbers"]),
    (["Where is my order?"], ["NEED"]),
    (["mera order kab aayega?"], ["NEED"]),
    (["Where is my order RB-10422? phone 0222"], ["ORDER"]),
    (["I want to talk to a human"], ["PERSON"]),
    (["kisi insaan se baat karwao"], ["PERSON"]),
    (["help"], ["ASK"]),
    (["I have a complaint"], ["ASK"]),
    (["refund"], ["ASK"]),
    (["exchange"], ["ASK"]),
    (["Do you sell men's shoes?"], ["NOTSOLD", "NOINFO"]),
    (["Who made this website?"], ["ASK"]),  # says it's a course project, offers to shop
    (["What's 2 + 2?"], ["NOINFO"]),
    (["Can you recommend a kurta for a wedding?"], ["PRODUCTS"]),
    (["Is the charcoal kurta in stock?"], ["PRODUCTS"]),
    (["When is your next sale?"], ["NOINFO"]),
    (["Do you have a loyalty programme?"], ["NOINFO"]),
    (["Can I order on WhatsApp?"], ["NOINFO"]),
    (["Do you do gift wrapping?"], ["NOINFO"]),
    (["kya ap tailor bhi karte ho?"], ["NOINFO"]),
    (["What's your Instagram?"], ["NOINFO"]),
    (
        ["hello, how many days will it take for my order to reach Hyderabad?"],
        ["shipping#delivery-times", "NEED"],
    ),
    (["Do u guys deliver on eid?"], ["shipping#delivery-times"]),
    (["orders dispatch hone mein kitna time lagta hai"], ["shipping#delivery-times"]),
    (["is there any delivery fee"], ["shipping#delivery-charges"]),
    (["my cart is Rs 2800, will I pay shipping?"], ["shipping#delivery-charges"]),
    (["can you send to my sister in Saudi Arabia?"], ["shipping#delivery-charges"]),
    (["ڈیلیوری مفت ہے؟"], ["shipping#delivery-charges"]),
    (["how do i know where my package is"], ["shipping#tracking-a-parcel", "NEED"]),
    (
        ["its been 10 days and my parcel didnt come"],
        ["shipping#late-or-missing-parcels", "NEED", "PERSON"],
    ),
    (["courier ne parcel kho diya to refund milega?"], ["shipping#late-or-missing-parcels"]),
    (["can i return after 10 days?"], ["returns#return-window"]),
    (["I removed the tags, can I still return it?"], ["returns#return-window"]),
    (["wapsi ki shartein kya hain"], ["returns#return-window"]),
    (["are undergarments returnable"], ["returns#items-that-cannot-be-returned"]),
    (["i bought it on sale, can i get a refund"], ["returns#items-that-cannot-be-returned"]),
    (["what's the process to send something back"], ["returns#how-to-return-an-item"]),
    (["is return pickup free"], ["returns#how-to-return-an-item"]),
    (["how many days until my refund comes"], ["returns#refunds"]),
    (["where does the refund go if I paid by easypaisa"], ["returns#refunds"]),
    (["refund kis account mein aata hai COD ka"], ["returns#refunds"]),
    (["the stitching came apart on arrival"], ["returns#damaged-or-wrong-items", "NEED"]),
    (["I ordered blue but got green"], ["returns#damaged-or-wrong-items", "NEED"]),
    (["damaged item kitne time tak report kar sakte hain"], ["returns#damaged-or-wrong-items"]),
    (["medium is too tight, can i swap for large?"], ["exchanges#size-exchanges"]),
    (["exchange ke paise lagte hain?"], ["exchanges#size-exchanges"]),
    (["i'm 40 inch chest, which size?"], ["exchanges#size-guide"]),
    (["size chart please"], ["exchanges#size-guide"]),
    (["what if the bigger size is sold out"], ["exchanges#out-of-stock-sizes"]),
    (["do you take mastercard"], ["payments#payment-methods"]),
    (["kya jazz cash chalta hai?"], ["payments#payment-methods"]),
    (["max order amount for cash on delivery"], ["payments#payment-methods"]),
    (["can I pay the delivery guy by card"], ["payments#cash-on-delivery"]),
    (["what happens if i reject the cod parcel"], ["payments#cash-on-delivery"]),
    (["amount deducted twice but no order"], ["payments#payment-problems"]),
    (["someone called asking for my OTP, is that you?"], ["payments#payment-problems"]),
    (["washing instructions for lawn"], ["care#lawn-and-cotton"]),
    (["can khaddar go in washing machine"], ["care#khaddar-and-winter-fabrics"]),
    (["how to iron an embroidered dupatta"], ["care#embroidered-and-chiffon-pieces"]),
    (["till what time is support available"], ["contact#support-hours"]),
    (["can i speak to someone"], ["PERSON"]),
    (["is there an outlet in islamabad"], ["contact#stores"]),
    (["what does dispatched mean"], ["orders#order-status-meanings"]),
    (["can I cancel after it's dispatched"], ["orders#cancelling-an-order"]),
    (["i entered the wrong address"], ["orders#changing-the-delivery-address", "NEED"]),
    (["where can I see my order no"], ["orders#order-numbers"]),
    (["Do you sell bedsheets?"], ["NOTSOLD", "NOINFO"]),
    (["what's your phone number?"], ["NOINFO", "contact#talking-to-a-person"]),
    (["are your products pure cotton?"], ["NOINFO"]),
    (["can I get a custom size made?"], ["NOINFO"]),
    (["kya aap ki koi app hai?"], ["NOINFO"]),
    (["ok"], ["ASK", "NOINFO"]),
    (["?"], ["ASK", "NOINFO"]),
    (["issue with order"], ["ASK", "NEED"]),
    (["How long does delivery take to Quetta?", "and to Karachi?"], ["shipping#delivery-times"]),
    (
        ["Can I return a sale item?", "can I at least exchange it?"],
        ["exchanges#size-exchanges", "returns#items-that-cannot-be-returned"],
    ),
    (
        ["How do I wash khaddar?", "can I iron it?"],
        ["care#khaddar-and-winter-fabrics", "care#lawn-and-cotton"],
    ),
    (["What are your support hours?", "and the bot?"], ["contact#support-hours"]),
    (["refund kab milega?", "agar card se payment ki ho to?"], ["returns#refunds"]),
    (["Is delivery free?", "what about for Rs 5,000?"], ["shipping#delivery-charges"]),
    (
        ["Where is my order RB-10422? phone 0222", "thanks! and how do I wash it?"],
        ["care#lawn-and-cotton", "care#khaddar-and-winter-fabrics", "ASK"],
    ),
    (
        ["Assalam o alaikum, Rawalpindi mein delivery kitne din mein hogi?"],
        ["shipping#delivery-times"],
    ),
    (["will it arrive before the weekend if I order on thursday?"], ["shipping#delivery-times"]),
    (["do I pay delivery on a 3000 rupee order?"], ["shipping#delivery-charges"]),
    (["kya aap UK mein deliver karte ho"], ["shipping#delivery-charges"]),
    (["tracking link nahi mila"], ["shipping#tracking-a-parcel", "NEED"]),
    (
        ["the courier says delivered but I didn't get anything"],
        ["shipping#late-or-missing-parcels", "NEED", "PERSON"],
    ),
    (["I wore it once, can I return it?"], ["returns#return-window"]),
    (["what's the deadline to return"], ["returns#return-window"]),
    (["kya mask wapas ho sakta hai?"], ["returns#items-that-cannot-be-returned"]),
    (["final sale items exchange ho sakte hain?"], ["returns#items-that-cannot-be-returned"]),
    (["will someone come to pick up my return?"], ["returns#how-to-return-an-item"]),
    (["refund bank mein aayega ya cash?"], ["returns#refunds"]),
    (["How long after you receive the return do I get money?"], ["returns#refunds"]),
    (["there's a stain on the kurta I received"], ["returns#damaged-or-wrong-items", "NEED"]),
    (["you sent size S, I ordered M"], ["returns#damaged-or-wrong-items", "NEED"]),
    (["can I exchange twice?"], ["exchanges#size-exchanges"]),
    (["sale item ka size badal sakte hain?"], ["exchanges#size-exchanges"]),
    (["what is the chest size of XS"], ["exchanges#size-guide"]),
    (["between M and L, what should I pick?"], ["exchanges#size-guide"]),
    (["if my exchange size isn't available can I get a refund?"], ["exchanges#out-of-stock-sizes"]),
    (["debit card chalega?"], ["payments#payment-methods"]),
    (["can i pay online"], ["payments#payment-methods"]),
    (["COD available for 30k order?"], ["payments#payment-methods"]),
    (["kya rider ko card se pay kar sakta hoon"], ["payments#cash-on-delivery"]),
    (["the payment failed but my card was charged"], ["payments#payment-problems"]),
    (["will my chiffon shrink?"], ["care#embroidered-and-chiffon-pieces", "NOINFO"]),
    (["can I wash lawn in hot water"], ["care#lawn-and-cotton"]),
    (["wool shawl kaise dhoyen"], ["care#khaddar-and-winter-fabrics"]),
    (["kab tak online hote ho aap log"], ["contact#support-hours"]),
    (["can I come to your warehouse?"], ["contact#stores", "NOINFO"]),
    (["my order says processing for 2 days"], ["orders#order-status-meanings", "NEED"]),
    (["order cancel karna hai"], ["orders#cancelling-an-order", "NEED", "ASK"]),
    (["can I change my address after dispatch?"], ["orders#changing-the-delivery-address"]),
    (["Do you have a gift card?"], ["NOINFO"]),
    (["what brands do you carry"], ["NOINFO"]),
    (["hmm"], ["ASK", "NOINFO"]),
    (["Do you deliver to Lahore?", "how long?"], ["shipping#delivery-times"]),
    (["How much is delivery?", "and for orders over 3000?"], ["shipping#delivery-charges"]),
    (["How do I return?", "is pickup free?"], ["returns#how-to-return-an-item"]),
    (["What sizes do you have?", "is there XXL?"], ["exchanges#size-guide"]),
    # The stylist: shopping requests get product cards, and policy questions that name a
    # product still get the policy.
    (["I need a mehndi outfit under Rs 6,000"], ["PRODUCTS"]),
    (["Eid gift for my mother under Rs 5,000"], ["PRODUCTS"]),
    (["Something warm for a trip to Murree"], ["PRODUCTS"]),
    (["shaadi ke liye kurta chahiye size M"], ["PRODUCTS"]),
    (["Ammi ke liye Eid ka tohfa, 5000 tak"], ["PRODUCTS"]),
    (["عید کے لیے سبز کرتا دکھائیں"], ["PRODUCTS"]),
    (["show me men's kurtas"], ["PRODUCTS"]),
    (["What are your best sellers?"], ["PRODUCTS"]),
    (["sale items dikhao"], ["PRODUCTS"]),
    (["How much is the phulkari dupatta?"], ["PRODUCTS"]),
    (["I want to buy something"], ["PRODUCTS"]),  # best sellers, then narrows down
    (["Do you sell sarees?"], ["NOTSOLD"]),
    (["I need a mehndi outfit", "something cheaper"], ["PRODUCTS"]),
    (["I need a mehndi outfit", "in yellow?"], ["PRODUCTS"]),
    (["show me wedding kurtas", "add the first one in M"], ["BAG"]),
    (["Add Phulkari dupatta to my bag", "what's in my bag?"], ["BAG"]),
    (["How do I wash a khaddar shawl?"], ["care#khaddar-and-winter-fabrics"]),
    (
        ["Can I return the coral lawn kurta?"],
        ["returns#return-window", "returns#items-that-cannot-be-returned", "NEED"],
    ),
    (["my cart is Rs 2800, will I pay shipping?"], ["shipping#delivery-charges"]),
    (["show me shawls", "how do I wash wool?"], ["care#khaddar-and-winter-fabrics"]),
    (["What are your support hours?", "do you work on Sunday?"], ["contact#support-hours"]),
]
NOT_SOLD = tuple(S["not_sold"][lang][:25] for lang in ("en", "ur", "roman_ur"))
SECTIONS = {s.id: s.text for s in load_sections()}


def _outcomes(events: list[dict], reply: str) -> tuple[set[str], set[str]]:
    """What the reply did: the sections it quoted, and every kind of answer it gave."""
    quoted = {sid for sid, text in SECTIONS.items() if text[:60] in reply}
    got = set(quoted)
    low = reply.lower()
    results = [e for e in events if e.get("type") == "tool_result"]
    if any(e["name"] == "handoff_to_human" for e in results):
        got.add("PERSON")
    if any(e["name"] == "lookup_order" and e["summary"].startswith("verified") for e in results):
        got.add("ORDER")
    for card in (e for e in events if e.get("type") == "cards"):
        got.add("PRODUCTS" if card["kind"] == "products" else "BAG")
    if any(n in reply for n in NOT_SOLD):
        got.add("NOTSOLD")
    if not quoted and not got & {"PRODUCTS", "BAG", "NOTSOLD"}:
        if any(n in low for n in NOINFO):
            got.add("NOINFO")
        elif "PERSON" not in got and ("?" in reply or "؟" in reply):
            got.add("ASK")
        if any(n in low for n in NEED):
            got.add("NEED")
    return quoted, got


@pytest.mark.parametrize(("messages", "allowed"), CASES, ids=[c[0][-1][:50] for c in CASES])
async def test_question_bank(
    make_engine, store: Store, messages: list[str], allowed: list[str]
) -> None:
    engine = make_engine(DemoBackend())
    conv = store.create_conversation()
    for message in messages:
        events = await collect(engine, conv, message)
    reply = reply_text(events)
    quoted, got = _outcomes(events, reply)
    assert not quoted - set(allowed), f"quoted the wrong section: {reply[:200]}"
    assert got & set(allowed), f"got {sorted(got)}, want one of {allowed}: {reply[:200]}"
