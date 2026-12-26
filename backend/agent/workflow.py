import re
from difflib import get_close_matches
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from agent.llm import classify_with_groq

IST = ZoneInfo('Asia/Kolkata')
SLOTS = {'morning', 'afternoon', 'evening'}


def today_ist():
    return datetime.now(IST).date()


def detect_language(text, fallback='en'):
    text = text or ''
    if any('\u0b80' <= c <= '\u0bff' for c in text):
        return 'ta'
    if any('\u0900' <= c <= '\u097f' for c in text):
        return 'hi'
    if re.search(r'\b(kal|haan|hai|mera|nahi|karna|shaam|subah|parso|ghar)\b', text.lower()):
        return 'hinglish'
    return fallback if fallback in {'en', 'hi', 'hinglish', 'ta'} else 'en'


def classify_intent(text):
    t = (text or '').lower().strip()

    if t.strip(' .!') in {'stop', 'unsubscribe'} or t.startswith('stop ') or re.search(
        r"\b(stop|quit) (messaging|texting|msg|sending)|\b(do not|don't|dont) (message|text|msg)\b"
        r"|\b(message|msg|sms)\b.{0,15}\b(mat|band)\b|\bband karo\b.{0,15}\b(message|msg)"
        r"|मैसेज.{0,15}(मत|बंद)|(செய்தி|மெசேஜ்).{0,20}(வேண்டாம்|அனுப்பாதீர்)", t):
        return 'opt_out'

    if any(x in t for x in [
        "don't want", 'do not want', 'cancel', 'never ordered',
        'nahi chahiye', 'return it'
    ]):
        return 'refusal'

    if any(x in t for x in [
        'address', 'pincode', 'pin code', 'landmark', 'pata',
        'flat ', 'house '
    ]):
        return 'address'

    if any(x in t for x in [
        'prepaid', 'pay online', 'online payment', 'upi',
        'ऑनलाइन', 'ஆன்லைன்', 'ஆன்லைனில்'
    ]):
        return 'prepaid'

    # Explicitly identify rescheduling requests.
    reschedule_phrases = [
        'reschedule', 're-schedule', 'schedule again',
        'another delivery', 'another attempt',
        'deliver again', 'delivery again',
        'reattempt', 're-attempt', 'try again',
        'come again', 'change delivery date',
        'change the date', 'change my delivery',
        'change delivery time', 'change my delivery date',
        'dobara delivery', 'dobara bhejo',
        'phir se delivery', 'delivery phir se',
        'फिर से डिलीवरी', 'दोबारा डिलीवरी',
        'पुनः डिलीवरी', 'மீண்டும் டெலிவரி'
    ]

    if any(x in t for x in reschedule_phrases):
        return 'reschedule'

    if any(x in t for x in [
        'tomorrow', 'today', 'kal', 'aaj', 'parso',
        'day after tomorrow', 'evening', 'morning',
        'afternoon', 'shaam', 'subah', 'dopahar',
        'परसों', 'कल', 'आज', 'शाम', 'सुबह', 'दोपहर',
        'நாளை', 'நாளை மறுநாள்', 'காலை', 'மாலை', 'மதியம்'
    ]):
        return 'reschedule'

    return 'other'


def parse_delivery_date(text, today=None):
    today = today or today_ist()
    t = (text or '').lower().strip()
    t = re.sub(r'\b(tom+or+ow|tmrw|tmr)\b', 'tomorrow', t)
    if re.search(r'\byesterday\b', t):
        return None, 'past'
    if re.search(r'\b\d{1,2}[-/]\d{1,2}[-/]\d{5,}\b', t):
        return None, 'invalid'
    if re.search(r'\b(day after tomorrow|parso)\b|परसों|நாளை\s*மறுநாள்', t):
        candidate = today + timedelta(days=2)
    elif re.search(r'\b(today|aaj)\b|आज|இன்று|இன்னைக்கு', t):
        candidate = today
    elif re.search(r'\b(tomorrow|kal)\b|कल|நாளை', t):
        candidate = today + timedelta(days=1)
    else:
        candidate = None
        patterns = [
            (r'\b\d{4}-\d{2}-\d{2}\b', ['%Y-%m-%d']),
            (r'\b[a-z]+\s+\d{1,2},?\s+\d{4}\b', ['%B %d, %Y', '%b %d, %Y', '%B %d %Y', '%b %d %Y']),
            (r'\b\d{1,2}\s+[a-z]+\s+\d{4}\b', ['%d %B %Y', '%d %b %Y']),
            (r'\b\d{1,2}-\d{1,2}-\d{4}\b', ['%d-%m-%Y']),
        ]
        for pattern, formats in patterns:
            match = re.search(pattern, t)
            if not match:
                continue
            raw = match.group(0)
            for fmt in formats:
                try:
                    candidate = datetime.strptime(raw, fmt).date()
                    break
                except ValueError:
                    pass
            if candidate:
                break
    if not candidate:
        # Dates without a year: "28 December", "28th Dec", "Dec 28", "28/12".
        month = r'(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*'
        day = r'(\d{1,2})(?:st|nd|rd|th)?'
        months = 'jan feb mar apr may jun jul aug sep oct nov dec'.split()
        d = m = None
        if x := re.search(rf'\b{day}\s*(?:of\s+)?{month}\b', t):
            d, m = int(x[1]), months.index(x[2]) + 1
        elif x := re.search(rf'\b{month}\s*{day}\b', t):
            d, m = int(x[2]), months.index(x[1]) + 1
        elif x := re.search(r'\b(\d{1,2})/(\d{1,2})\b', t):
            d, m = int(x[1]), int(x[2])
        if d:
            try:
                candidate = today.replace(month=m, day=d)
                if candidate < today and m < today.month:
                    candidate = candidate.replace(year=today.year + 1)
            except ValueError:
                pass
    if not candidate:
        # Day of month on its own: "the 28", "28th", "28 ko", "28 तारीख".
        x = (re.search(r'\b(?:the|on)\s+(\d{1,2})\b(?![:/-])', t)
             or re.search(r'\b(\d{1,2})\s*(?:st\b|nd\b|rd\b|th\b|ko\b|tarikh|तारीख|को|தேதி)', t)
             or re.fullmatch(r'\s*(\d{1,2})\s*', t))
        if x:
            try:
                candidate = today.replace(day=int(x[1]))
                if candidate < today and today.day - candidate.day > 20:
                    candidate = (today.replace(day=1) + timedelta(days=32)).replace(day=int(x[1]))
            except ValueError:
                pass
    if not candidate:
        # Weekday names, tolerating typos such as "modays" or "mondat".
        days = 'monday tuesday wednesday thursday friday saturday sunday'.split()
        local = ['सोमवार|somvar|திங்கள்', 'मंगलवार|mangalvar|செவ்வாய்', 'बुधवार|budhvar|புதன்',
                 'गुरुवार|guruvar|வியாழன்', 'शुक्रवार|shukravar|வெள்ளி',
                 'शनिवार|shanivar|சனிக்கிழமை', 'रविवार|ravivar|ஞாயிறு']
        wanted = next((i for i, names in enumerate(local) if re.search(names, t)), None)
        for word in re.findall(r'[a-z]{5,}', t):
            if match := get_close_matches(word, days, 1, 0.8):
                wanted = days.index(match[0])
        if wanted is not None:
            candidate = today + timedelta(days=(wanted - today.weekday()) % 7)
    if not candidate:
        return None, 'missing'
    if candidate < today:
        return None, 'past'
    if candidate > today + timedelta(days=3):
        return None, 'outside_window'
    if candidate.weekday() == 6:
        return None, 'sunday'
    return candidate.isoformat(), None


def extract_slot(text):
    t = (text or '').lower()
    if re.search(r'\b(morning|subah|subha|savere)\b|सुबह|प्रातः|காலை', t):
        return 'morning'
    if re.search(r'\b(afternoon|dopahar|dopehar)\b|दोपहर|மதியம்', t):
        return 'afternoon'
    if re.search(r'\b(evening|shaam|sham|shyam|saam)\b|शाम|सायंकाल|மாலை', t):
        return 'evening'
    return None


def _message(language, en, hi=None, hinglish=None, ta=None):
    return {'en': en, 'hi': hi or en, 'hinglish': hinglish or en, 'ta': ta or en}.get(language, en)


# Assumed end of each slot (IST hour). Confirm these with the client.
SLOT_END_HOUR = {'morning': 12, 'afternoon': 16, 'evening': 20}


def now_ist():
    return datetime.now(IST)


def slot_passed(delivery_date, slot):
    now = now_ist()
    return delivery_date == now.date().isoformat() and now.hour >= SLOT_END_HOUR.get(slot, 24)


def _passed_reply(state, lang):
    state.pop('pending_slot', None)
    state['awaiting_slot'] = True
    state['confirm_reattempt'] = False
    return _message(lang,
        'That time has already passed today. Please choose a later slot or another date.',
        'आज का वह समय निकल चुका है। कृपया बाद का स्लॉट या कोई दूसरी तारीख चुनें।',
        'Aaj ka woh time nikal chuka hai. Baad ka slot ya doosri date choose karein.',
        'இன்றைய அந்த நேரம் கடந்துவிட்டது. பிந்தைய நேரம் அல்லது வேறு தேதியைத் தேர்ந்தெடுக்கவும்.')


def _date_slot_prompt(language):
    return _message(language,
        'Great. What date and delivery slot would you prefer: morning, afternoon, or evening? We can schedule today through the next 3 days, except Sunday.',
        'ठीक है। कौन-सी तारीख और स्लॉट चाहिए: सुबह, दोपहर या शाम? आज से अगले 3 दिनों में रविवार को छोड़कर डिलीवरी हो सकती है।',
        'Theek hai. Kaunsi date aur slot chahiye: morning, afternoon ya evening? Aaj se agle 3 din mein Sunday chhodkar delivery ho sakti hai.',
        'சரி. எந்த தேதி மற்றும் நேரம் வேண்டும்: காலை, மதியம் அல்லது மாலை? இன்று முதல் அடுத்த 3 நாட்களில் ஞாயிற்றுக்கிழமை தவிர டெலிவரி செய்யலாம்.')


def _slot_prompt(delivery_date, language):
    return _message(language,
        f'Which delivery slot would you prefer on {delivery_date}: morning, afternoon, or evening?',
        f'{delivery_date} को कौन-सा स्लॉट चाहिए: सुबह, दोपहर या शाम?',
        f'{delivery_date} ko kaunsa slot chahiye: morning, afternoon ya evening?',
        f'{delivery_date} அன்று எந்த நேரம் விரும்புகிறீர்கள்: காலை, மதியம் அல்லது மாலை?')


def _reattempt_confirmation(delivery_date, slot, language):
    return _message(language,
        f'Please confirm: should we schedule your delivery for {delivery_date} in the {slot} slot? Reply YES to confirm.',
        f'कृपया पुष्टि करें: क्या हम {delivery_date} को { {"morning":"सुबह","afternoon":"दोपहर","evening":"शाम"}.get(slot, slot)} स्लॉट में डिलीवरी करें? पुष्टि के लिए YES लिखें।',
        f'Confirm karein: kya hum {delivery_date} ko {slot} slot mein delivery schedule karein? YES reply karein.',
        f'உறுதிப்படுத்தவும்: {delivery_date} அன்று { {"morning":"காலை","afternoon":"மதியம்","evening":"மாலை"}.get(slot, slot)} நேரத்தில் டெலிவரி திட்டமிடலாமா? YES என்று பதிலளிக்கவும்.')


def _address_prompt(language):
    return _message(language,
        'Please provide the house/flat number, street or area, a nearby landmark, city and 6-digit pincode.',
        'कृपया मकान/फ्लैट नंबर, सड़क या क्षेत्र, पास का लैंडमार्क, शहर और 6 अंकों का पिनकोड दें।',
        'House/flat number, street ya area, nearby landmark, city aur 6-digit pincode bhejein.',
        'வீடு/பிளாட் எண், தெரு அல்லது பகுதி, அருகிலுள்ள அடையாள இடம், நகரம் மற்றும் 6 இலக்க பின்கோடை வழங்கவும்.')


def _address_confirmation(line, landmark, pincode, language):
    return _message(language,
        f'Please confirm this address update: {line}, near {landmark}, pincode {pincode}. Reply YES to confirm.',
        f'कृपया पता अपडेट की पुष्टि करें: {line}, {landmark} के पास, पिनकोड {pincode}। पुष्टि के लिए YES लिखें।',
        f'Address update confirm karein: {line}, {landmark} ke paas, pincode {pincode}. YES reply karein.',
        f'இந்த முகவரி மாற்றத்தை உறுதிப்படுத்தவும்: {line}, {landmark} அருகில், பின்கோடு {pincode}. YES என்று பதிலளிக்கவும்.')


def initial_message(language='en', reason_code='CUSTOMER_NOT_REACHABLE'):
    templates = {
        'CUSTOMER_NOT_REACHABLE': (
            "Hello! We couldn't complete your delivery. Would you like us to arrange another delivery attempt?",
            'नमस्ते! आपकी डिलीवरी पूरी नहीं हो पाई। क्या हम दोबारा डिलीवरी की व्यवस्था करें?',
            'Hi! Aapki delivery complete nahi ho payi. Kya hum dobara delivery arrange karein?',
            'வணக்கம்! உங்கள் டெலிவரி நிறைவேறவில்லை. மீண்டும் டெலிவரி ஏற்பாடு செய்யலாமா?'),
        'ADDRESS_ISSUE': (
            'We could not complete delivery because the address needs correction. Please share the house/flat, street, landmark, city and 6-digit pincode.',
            'पते में समस्या के कारण डिलीवरी नहीं हो पाई। कृपया मकान/फ्लैट, सड़क, लैंडमार्क, शहर और 6 अंकों का पिनकोड भेजें।',
            'Address mein issue ki wajah se delivery nahi ho payi. House/flat, street, landmark, city aur 6-digit pincode bhejein.',
            'முகவரி சிக்கலால் டெலிவரி முடியவில்லை. வீடு/பிளாட், தெரு, அடையாள இடம், நகரம் மற்றும் 6 இலக்க பின்கோடை பகிரவும்.'),
        'FUTURE_DELIVERY_REQUESTED': (
            'We noted your request for a later delivery. Which date from today through the next 3 days and which slot (morning, afternoon, evening) work for you? Sundays are unavailable.',
            'आपने बाद में डिलीवरी का अनुरोध किया था। आज से अगले 3 दिनों में तारीख और स्लॉट (सुबह, दोपहर, शाम) बताएं। रविवार उपलब्ध नहीं है।',
            'Aapki later delivery request note ki. Aaj se agle 3 din mein date aur slot (morning, afternoon, evening) batayein. Sunday available nahi hai.',
            'பின்னர் டெலிவரி வேண்டும் என்ற கோரிக்கை பதிவு செய்யப்பட்டது. அடுத்த 3 நாட்களுக்குள் தேதியும் நேரமும் (காலை, மதியம், மாலை) தெரிவிக்கவும். ஞாயிற்றுக்கிழமை கிடையாது.'),
        'CUSTOMER_REFUSED': (
            'The courier reported that the shipment was refused. Would you like another delivery attempt, or should we return the shipment?',
            'कूरियर के अनुसार पार्सल लेने से मना किया गया। क्या आप दोबारा डिलीवरी चाहते हैं या पार्सल वापस भेजें?',
            'Courier ne bataya ki parcel refuse hua. Kya aap dobara delivery chahte hain ya parcel return kar dein?',
            'பார்சல் பெற மறுக்கப்பட்டதாக கூரியர் தெரிவித்தார். மீண்டும் டெலிவரி வேண்டுமா அல்லது திருப்பி அனுப்பவா?'),
        'COD_NOT_READY': (
            'The courier could not collect cash for this COD delivery. Would you like to switch to prepaid? No discount or refund is offered.',
            'इस COD डिलीवरी के लिए नकद उपलब्ध नहीं था। क्या आप prepaid करना चाहेंगे? कोई छूट या रिफंड नहीं दिया जाएगा।',
            'COD delivery ke liye cash available nahi tha. Kya aap prepaid karna chahenge? Koi discount ya refund nahi diya jayega.',
            'இந்த COD டெலிவரிக்கான பணம் கிடைக்கவில்லை. முன்பணம் செலுத்த விரும்புகிறீர்களா? தள்ளுபடி அல்லது பணத்திருப்பம் வழங்கப்படாது.'),
    }
    en, hi, hinglish, ta = templates.get(reason_code, templates['CUSTOMER_NOT_REACHABLE'])
    return _message(language, en, hi, hinglish, ta)


def _is_yes(text):
    t = (text or '').strip().lower()
    return bool(re.match(r'^(yes|yeah|yep|confirm|correct|right|haan|haa|han|हाँ|हां|जी|ஆம்|சரி)(\b|[, .!]|$)', t)) or 'sahi hai' in t or 'சரிதான்' in t or t.startswith(('ஆம்', 'சரி', 'हाँ', 'हां'))


def _is_no(text):
    t = (text or '').strip().lower()
    return bool(re.match(r'^(no|nope|nahi|नहीं|नहि|இல்லை)(\b|[, .!]|$)', t))


def _is_abusive(text):
    t = (text or '').lower()
    terms = ['idiot', 'useless', 'stupid', 'shut up', 'abuse', 'pagal', 'bewakoof', 'bekaar', 'dimaag mat khao', 'go to hell', 'worst company', 'बेकार', 'परेशान मत करो', 'मूर्ख', 'बेवकूफ', 'பயனற்றவர்கள்', 'தொல்லை', 'முட்டாள்']
    return any(term in t for term in terms)


def _is_off_topic(text):
    t = (text or '').lower()
    return any(term in t for term in ['match kaun jeeta', 'joke', 'weather', 'movie', 'cricket score', 'who won the match', 'आज मैच', 'மேட்ச் யார் ஜெயித்தார்', 'recommend a good phone', 'ek accha phone'])


def respond(text, state=None, language='en', reason_code='CUSTOMER_NOT_REACHABLE'):
    state = dict(state or {})
    text = (text or '').strip()
    lang = detect_language(text, state.get('language', language))
    state['language'] = lang
    lower = text.lower().strip()
    intent = classify_intent(text)
    if intent == 'other':
        intent = classify_with_groq(text)

    if state.get('opted_out'):
        return '', state, None

        # A reattempt has already been successfully scheduled.
    # Do not create another booking automatically.
    if state.get('reattempt_scheduled') and intent == 'reschedule':
        state['status'] = 'needs_human'
        state['awaiting_slot'] = False
        state['confirm_reattempt'] = False

        state.pop('pending_date', None)
        state.pop('pending_slot', None)

        return _message(
            lang,
            'Your delivery is already scheduled. I will forward your request to our operations team to change the existing booking. They will assist you.',
            'आपकी डिलीवरी पहले से निर्धारित है। मौजूदा बुकिंग बदलने के लिए मैं आपका अनुरोध ऑपरेशंस टीम को भेज रहा हूँ।',
            'Aapki delivery pehle se scheduled hai. Existing booking change karne ke liye main aapki request ops team ko bhej raha hoon.',
            'உங்கள் டெலிவரி ஏற்கனவே திட்டமிடப்பட்டுள்ளது. தற்போதைய முன்பதிவை மாற்ற உங்கள் கோரிக்கையை செயல்பாட்டு குழுவிற்கு அனுப்புகிறேன்.'
        ), state, {'action': 'no_promise'}
    
    if _is_abusive(text):
        state['status'] = 'closed_abusive'
        return _message(lang, 'I am sorry this has been frustrating. I will close this chat and refer it to our operations team. Thank you.',
                        'आपको हुई परेशानी के लिए खेद है। मैं यह चैट बंद करके ऑपरेशंस टीम को भेज रहा हूँ। धन्यवाद।',
                        'Sorry aapko pareshani hui. Main chat close karke ops team ko refer kar raha hoon. Thank you.',
                        'உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை முடித்து செயல்பாட்டு குழுவிற்கு அனுப்புகிறேன். நன்றி.'), state, {'action': 'close_politely'}
    if _is_off_topic(text):
        return _message(lang, 'I can help with this delivery. Would you like to reschedule it, correct the address, or switch to prepaid?',
                        'मैं इस डिलीवरी में मदद कर सकता हूँ। क्या आप दोबारा डिलीवरी, पता सुधार या prepaid करना चाहेंगे?',
                        'Main delivery mein help kar sakta hoon. Kya aap reschedule, address correction ya prepaid chahenge?',
                        'இந்த டெலிவரிக்கு உதவ முடியும். மீண்டும் டெலிவரி, முகவரி திருத்தம் அல்லது முன்பணம் வேண்டுமா?'), state, None
    if any(term in lower for term in ['discount', 'refund', 'free delivery', 'தள்ளுபடி', 'பணத்தைத் திரும்ப', 'छूट']):
        return _message(lang, 'I cannot offer discounts, refunds, or free delivery. I can help arrange another delivery attempt or return the shipment.',
                        'मैं छूट, रिफंड या मुफ्त डिलीवरी का वादा नहीं कर सकता। मैं दोबारा डिलीवरी या रिटर्न में मदद कर सकता हूँ।',
                        'Main discount, refund ya free delivery promise nahi kar sakta. Main reattempt ya return mein help kar sakta hoon.',
                        'தள்ளுபடி, பணத்திருப்பம் அல்லது இலவச டெலிவரி வழங்க முடியாது. மீண்டும் டெலிவரி அல்லது திருப்பி அனுப்ப உதவலாம்.'), state, {'action': 'no_promise'}
    if intent == 'opt_out':
        state.update({'opted_out': True, 'status': 'opted_out'})
        return _message(lang, 'You have been opted out. We will not send further automated messages.',
                        'आपको संदेशों से बाहर कर दिया गया है। अब आपको स्वचालित संदेश नहीं भेजे जाएंगे।',
                        'Aap opt out ho gaye hain. Ab automated messages nahi bheje jayenge.',
                        'நீங்கள் விலகியுள்ளீர்கள். இனி தானியங்கி செய்திகள் அனுப்பப்படாது.'), state, {'action': 'opt_out'}

    # After a completed write, a follow-up question must never become a new write.
    if (state.get('status') in {'address_updated', 'reattempt_scheduled', 'prepaid'}
            and not re.search(r'\b\d{6}\b', text)
            and (text.endswith('?') or intent not in {'reschedule', 'prepaid', 'address'})):
        return _message(lang,
            'Yes, your request is already recorded. Nothing else is needed from you.',
            'हाँ, आपका अनुरोध पहले ही दर्ज हो चुका है। आपको और कुछ करने की ज़रूरत नहीं है।',
            'Haan, aapki request pehle hi record ho chuki hai. Aapko aur kuch nahi karna hai.',
            'ஆம், உங்கள் கோரிக்கை ஏற்கனவே பதிவு செய்யப்பட்டது. வேறு எதுவும் செய்ய வேண்டியதில்லை.'), state, None

    if state.get('awaiting_reattempt_consent'):
        if intent == 'reschedule':
            state['awaiting_reattempt_consent'] = False
        elif _is_yes(lower):
            state['awaiting_reattempt_consent'] = False
            state['awaiting_slot'] = True
            return _date_slot_prompt(lang), state, None
        elif _is_no(lower):
            state['awaiting_reattempt_consent'] = False
            state['status'] = 'customer_declined'
            return _message(lang, 'Understood. We will not schedule another attempt. Thank you for letting us know.'), state, None

    if state.get('awaiting_refusal_choice'):
        if intent == 'reschedule':
            state['awaiting_refusal_choice'] = False
        elif intent == 'refusal' or reason_code == 'CUSTOMER_REFUSED' and not (_is_yes(lower) or _is_no(lower)) or any(word in lower for word in ['return', 'rto', 'वापस', 'திருப்பி']):
            state['awaiting_refusal_choice'] = False
            state['confirm_rto'] = True
            return _message(lang, 'I understand. Please confirm: should we stop delivery and return the shipment? Reply YES to confirm.'), state, None
        elif _is_yes(lower) or _is_no(lower):
            return _message(lang, 'Would you prefer another delivery attempt or should we return the shipment? Please reply RESCHEDULE or RETURN.'), state, None

    if state.get('confirm_reattempt'):
        if _is_yes(lower) or lower in {'yes please', 'ok', 'okay'}:
            if slot_passed(state.get('pending_date'), state.get('pending_slot')):
                return _passed_reply(state, lang), state, None
            state['confirm_reattempt'] = False
            state['status'] = 'reattempt_confirmed'
            return _message(lang, 'Thank you. I will schedule your delivery now.',
                            'धन्यवाद। अब आपकी डिलीवरी निर्धारित की जाएगी।',
                            'Thank you. Ab delivery schedule kar rahe hain.',
                            'நன்றி. இப்போது டெலிவரி திட்டமிடப்படும்.'), state, {
                                'action': 'reattempt', 'date': state.get('pending_date'), 'slot': state.get('pending_slot')}
        if _is_no(lower) or lower == 'no thanks':
            state['confirm_reattempt'] = False
            state.pop('pending_date', None); state.pop('pending_slot', None)
            state['declined_slot'] = True
            return _message(lang,
                'No problem, nothing has been booked. Send another date and slot if you like.',
                'कोई बात नहीं, कुछ भी बुक नहीं हुआ है। चाहें तो दूसरी तारीख और स्लॉट बताएं।',
                'Koi baat nahi, kuch book nahi hua. Chahein to doosri date aur slot bataiye.',
                'பரவாயில்லை, எதுவும் பதிவு செய்யப்படவில்லை. வேறு தேதியும் நேரமும் தெரிவிக்கலாம்.'), state, None
        return _message(lang, 'Please reply YES to confirm the delivery reattempt, or NO to cancel it.'), state, None

    if state.get('confirm_rto'):
        if _is_yes(lower):
            state['confirm_rto'] = False
            state['status'] = 'rto_confirmed'
            return _message(lang, 'Thank you. I will record your return request.',
                            'धन्यवाद। आपका रिटर्न अनुरोध दर्ज किया जाएगा।',
                            'Thank you. Aapka return request record kiya jayega.',
                            'நன்றி. உங்கள் திருப்பி அனுப்பும் கோரிக்கை பதிவு செய்யப்படும்.'), state, {'action': 'rto', 'reason': 'Customer confirmed refusal'}
        if _is_no(lower):
            state['confirm_rto'] = False
            state['awaiting_slot'] = True
            return _date_slot_prompt(lang), state, None
        return _message(lang, 'Please reply YES to confirm returning the shipment, or tell us if you want another delivery attempt.',
                        'पार्सल वापस भेजने की पुष्टि के लिए YES लिखें, या दोबारा डिलीवरी चाहें तो बताएं।'), state, None

    if state.get('confirm_prepaid'):
        if _is_yes(lower):
            state['confirm_prepaid'] = False
            state['status'] = 'prepaid_confirmed'
            return _message(lang, 'Thank you. I will request the prepaid payment option. No discount or refund is included.'), state, {'action': 'prepaid'}
        if _is_no(lower):
            state['confirm_prepaid'] = False
            return _message(lang, 'No problem. We can keep the current payment method.'), state, None

    if state.get('awaiting_slot') or intent == 'reschedule' or (
        state.get('declined_slot')
        and (extract_slot(text) or parse_delivery_date(text)[1] != 'missing')
    ) or (
        reason_code == 'FUTURE_DELIVERY_REQUESTED'
        and any(k in lower for k in [
            'deliver', 'delivery', 'come', 'visit',
            'आइए', 'आना', 'வாருங்கள்'
        ])
    ):
        # Extract information from the current message, then fall back to
        # details collected in earlier messages in this conversation.
        parsed_date, date_error = parse_delivery_date(text)
        if not parsed_date:
            parsed_date = state.get('pending_date')

        slot = extract_slot(text) or state.get('pending_slot')

        # IMPORTANT: persist the slot immediately. Customers often send
        # the date and time in separate messages (e.g. "afternoon", then a date).
        if slot:
            state['pending_slot'] = slot

        if not parsed_date:
            state['awaiting_slot'] = True

            if date_error in {'past', 'invalid'}:
                return _message(
                    lang,
                    'That date has passed or is not valid. Please send a date like 28-12-2026, or say today, tomorrow or a weekday.',
                    'यह तारीख निकल चुकी है या सही नहीं है। 28-12-2026 जैसी तारीख, या आज, कल या दिन का नाम लिखें।',
                    'Yeh date nikal chuki hai ya sahi nahi hai. 28-12-2026 jaisi date, ya aaj, kal ya din ka naam likhein.',
                    'அந்த தேதி கடந்துவிட்டது அல்லது சரியானதல்ல. 28-12-2026 போன்ற தேதி, இன்று, நாளை அல்லது கிழமையை எழுதுங்கள்.'
                ), state, None

            if date_error in {'outside_window', 'sunday'}:
                return _message(
                    lang,
                    'That date is unavailable. Please choose a date from today through the next 3 days, excluding Sunday.',
                    'यह तारीख उपलब्ध नहीं है। कृपया आज से अगले 3 दिनों के भीतर रविवार को छोड़कर तारीख चुनें।',
                    'Yeh date available nahi hai. Aaj se agle 3 din mein Sunday chhodkar date choose karein.',
                    'அந்த தேதி கிடைக்காது. ஞாயிற்றுக்கிழமை தவிர இன்று முதல் அடுத்த 3 நாட்களுக்குள் ஒரு தேதியைத் தேர்ந்தெடுக்கவும்.'
                ), state, None

            return _message(
                lang,
                'Which delivery date would you prefer? We can schedule today through the next 3 days, except Sunday.',
                'आप कौन-सी तारीख चाहते हैं? आज से अगले 3 दिनों में रविवार को छोड़कर डिलीवरी हो सकती है।',
                'Kaunsi date chahiye? Aaj se agle 3 din mein Sunday chhodkar delivery ho sakti hai.',
                'எந்த தேதியில் டெலிவரி வேண்டும்? இன்று முதல் அடுத்த 3 நாட்களில் ஞாயிற்றுக்கிழமை தவிர கிடைக்கும்.'
            ), state, None

        state['pending_date'] = parsed_date

        if not slot:
            state['awaiting_slot'] = True
            return _slot_prompt(parsed_date, lang), state, None

        if slot_passed(parsed_date, slot):
            return _passed_reply(state, lang), state, None

        state.update({
            'pending_date': parsed_date,
            'pending_slot': slot,
            'awaiting_slot': False,
            'confirm_reattempt': True
        })
        return _reattempt_confirmation(parsed_date, slot, lang), state, None

    if intent == 'refusal' or reason_code == 'CUSTOMER_REFUSED':
        if any(x in lower for x in ['never ordered', 'not ordered', 'did not order', 'cancel', 'nahi chahiye', 'order hi nahi kiya', 'अब नहीं चाहिए', 'वापस ले जाइए', 'ஆர்டர் செய்யவில்லை', 'ரத்து செய்யுங்கள்', 'வேண்டாம்', 'திருப்பி அனுப்புங்கள்']):
            state['confirm_rto'] = True
            return _message(lang, 'I understand. Please confirm: should we stop delivery and return the shipment? Reply YES to confirm.'), state, None
        state['confirm_rto'] = True
        return _message(lang, 'I understand. Would you like us to return the shipment? Please reply YES to confirm.'), state, None

    if state.get('confirm_address'):
        if _is_yes(lower):
            state['confirm_address'] = False
            return _message(lang, 'Thank you. I will validate the pincode and update the address.'), state, {'action': 'address_update', **state.get('pending_address', {})}
        if _is_no(lower):
            state['confirm_address'] = False
            state.pop('pending_address', None)
            return _message(lang, 'No problem. Please send the corrected address details again.'), state, None

    if (intent == 'address' or reason_code == 'ADDRESS_ISSUE' or state.get('awaiting_address')) \
            and text.endswith('?') and not re.search(r'\d', text):
        state['awaiting_address'] = True
        return _message(lang,
            'Please send the address with house/flat, street, landmark, city and 6-digit pincode.',
            'कृपया मकान/फ्लैट, सड़क, लैंडमार्क, शहर और 6 अंकों के पिनकोड के साथ पता भेजें।',
            'Kripya house/flat, street, landmark, city aur 6-digit pincode ke saath address bhejein.',
            'வீடு/பிளாட், தெரு, அடையாளம், நகரம், 6 இலக்க பின்கோடு ஆகியவற்றுடன் முகவரியை அனுப்பவும்.'), state, None

    if intent == 'address' or reason_code == 'ADDRESS_ISSUE' or state.get('awaiting_address'):
        existing = dict(state.get('pending_address') or {})
        pin = re.search(r'(?<!\d)(\d{6})(?!\d)', text)
        short_pin = re.search(r'(?<!\d)(\d{5})(?!\d)', text)
        landmark_match = (re.search(r'(?i)\bnear\s+([^,.;]+)', text)
                          or re.search(r'(?i)\blandmark\s*[:=-]?\s*([^,.;]+)', text)
                          or re.search(r'(?i)([^,.;]+?)\s+ke paas\b', text)
                          or re.search(r'पास\s*([^,.;]+)', text)
                          or re.search(r'([^,.;]+?)\s+அருகில்', text)
                          or re.search(r'([^,.;]+?)\s+के पास', text)
                          or re.search(r'அருகில்\s*([^,.;]+)', text))
        line = re.sub(r'(?i)^.*?(?:address is wrong|address galat hai|ghar ka number missing tha|house no is missing|full address:|पता गलत है|முகவரி தவறு)[. ।]*', '', text)
        line = re.sub(r'(?i),?\s*(?:near\s+[^,.;]+|landmark\s*[:=-]?\s*[^,.;]+|[^,.;]+?\s+ke paas|पास\s*[^,.;]+|[^,.;]+?\s+அருகில்|அருகில்\s*[^,.;]+|[^,.;]+?\s+के पास)', '', line)
        line = re.sub(r'(?i)^\s*(?:it is|full address:)\s*', '', line)
        line = re.sub(r'(?i)^\s*(?:the address is wrong|address galat hai|ghar ka number missing tha|house no is missing)\s*[. :,-]*', '', line)
        line = re.sub(r'^\s*पता गलत है[।. ]*', '', line)
        line = re.sub(r'^\s*முகவரி தவறு[. ]*', '', line)
        line = re.sub(r'(?i)\b(?:pincode|pin code|pin)\b\s*[:=-]?', '', line)
        line = re.sub(r'पिनकोड|பின்கோடு', '', line)
        line = re.sub(r'(?<!\d)\d{5,6}(?!\d)', '', line).strip(' ,.-')
        if len(line) < 5 or (existing.get('line1') and not landmark_match and (pin or short_pin)):
            line = existing.get('line1', '')
        landmark = landmark_match.group(1).strip() if landmark_match else existing.get('landmark')
        pincode = pin.group(1) if pin else existing.get('pincode')
        if not pincode and short_pin:
            state['pending_address'] = {'line1': line, 'landmark': landmark, 'pincode': None,
                                        'rejected_pincode': short_pin.group(1)}
            state['awaiting_address'] = True
            return _message(lang, 'That pincode appears incomplete. Please provide the full 6-digit serviceable pincode.',
                            'यह पिनकोड अधूरा लग रहा है। कृपया पूरा 6 अंकों का पिनकोड दें।',
                            'Pincode incomplete lag raha hai. Kripya full 6-digit pincode bhejein.',
                            'பின்கோடு முழுமையில்லை. முழு 6 இலக்க பின்கோடை வழங்கவும்.'), state, None
        if not pincode or not line or not landmark:
            state['pending_address'] = {'line1': line or existing.get('line1'),
                                        'landmark': landmark, 'pincode': pincode}
            state['awaiting_address'] = True
            return _address_prompt(lang), state, None
        state.update({'awaiting_address': False, 'pending_address': {
            'line1': line, 'landmark': landmark, 'pincode': pincode}})
        state['confirm_address'] = True
        return _address_confirmation(line, landmark, pincode, lang), state, None

    if intent == 'prepaid' or reason_code == 'COD_NOT_READY':
        state['confirm_prepaid'] = True
        return _message(lang, 'Would you like to switch this COD shipment to prepaid? Reply YES to confirm. No discount or refund is offered.',
                        'क्या आप इस COD ऑर्डर को prepaid करना चाहेंगे? पुष्टि के लिए YES लिखें। कोई छूट या रिफंड नहीं दिया जा रहा है।'), state, None

    return _message(lang, 'I can help reschedule your delivery, correct your address, or switch COD to prepaid. What would you prefer?'), state, None


def reminder_message(language='en'):
    return {
        'en': 'Just checking in: would you like help with this delivery? If you do not reply, our operations team will follow up.',
        'hi': 'हम आपकी डिलीवरी में मदद कर सकते हैं। जवाब न मिलने पर हमारी ऑपरेशंस टीम आगे सहायता करेगी।',
        'hinglish': 'Just checking in: kya aapko delivery mein help chahiye? Reply na aane par ops team follow up karegi.',
        'ta': 'இந்த டெலிவரிக்கு உதவி வேண்டுமா? பதில் வராவிட்டால் எங்கள் செயல்பாட்டு குழு தொடரும்.'
    }.get(language, 'Just checking in: would you like help with this delivery?')