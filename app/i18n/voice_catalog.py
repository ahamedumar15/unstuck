"""Translations for the voice assistant: states, transcript preview, errors and spoken replies.

Sinhala and Tamil were written for this prototype; have native speakers review them.
"""

from __future__ import annotations

VOICE_MESSAGES: dict[str, dict[str, str]] = {
    "voice.lang.en": {"en": "English", "si": "ඉංග්‍රීසි", "ta": "ஆங்கிலம்"},
    "voice.lang.si": {"en": "Sinhala", "si": "සිංහල", "ta": "சிங்களம்"},
    "voice.lang.ta": {"en": "Tamil", "si": "දෙමළ", "ta": "தமிழ்"},

    # ---------------------------------------------------------------- time-of-day greeting (app/core/greeting.py)
    # Shown on screen (the chat's welcome and the Overview title). Only Voice mode's hello says the name aloud.
    "greet.morning": {"en": "Good morning", "si": "සුභ උදෑසනක්", "ta": "காலை வணக்கம்"},
    "greet.afternoon": {"en": "Good afternoon", "si": "සුභ දහවලක්", "ta": "மதிய வணக்கம்"},
    "greet.evening": {"en": "Good evening", "si": "සුභ සන්ධ්‍යාවක්", "ta": "மாலை வணக்கம்"},
    "greet.morning.name": {"en": "Good morning, {name}", "si": "සුභ උදෑසනක්, {name}",
                           "ta": "காலை வணக்கம், {name}"},
    "greet.afternoon.name": {"en": "Good afternoon, {name}", "si": "සුභ දහවලක්, {name}",
                             "ta": "மதிய வணக்கம், {name}"},
    "greet.evening.name": {"en": "Good evening, {name}", "si": "සුභ සන්ධ්‍යාවක්, {name}",
                           "ta": "மாலை வணக்கம், {name}"},
    # The one-time question in the chat's welcome (until a name is saved or the user skips it).
    "greet.ask_name": {"en": "What should I call you?", "si": "මම ඔබව හඳුන්වන්නේ කෙසේද?",
                       "ta": "உங்களை நான் எப்படி அழைக்கட்டும்?"},
    "greet.ask_name_hint": {"en": "Your name is only used to greet you. It stays on this laptop, except in Voice "
                                  "mode, which sends it to Google Gemini to say hello.",
                            "si": "ඔබේ නම ඔබට සුබපැතීමට පමණක් භාවිත වේ. එය මෙම ලැප්ටොප් එකේ තැබේ; හඬ මාදිලියේදී "
                                  "පමණක්, ඔබට සුබපැතීම සඳහා එය Google Gemini වෙත යවනු ලැබේ.",
                            "ta": "உங்கள் பெயர் உங்களை வாழ்த்த மட்டுமே பயன்படுத்தப்படும். அது இந்த லேப்டாப்பிலேயே "
                                  "இருக்கும்; குரல் பயன்முறையில் மட்டும், வணக்கம் சொல்ல அது Google Gemini-க்கு "
                                  "அனுப்பப்படும்."},

    # ---------------------------------------------------------------- small talk (no diagnosis)
    "chat.greeting": {
        "en": "Hi! I'm Unstuck. Tell me what's wrong with your laptop, for example \"my laptop is slow\", and I'll "
              "check it.",
        "si": "ආයුබෝවන්! මම Unstuck. ඔබේ ලැප්ටොප් එකේ ගැටලුව කියන්න, උදාහරණයක් ලෙස \"මගේ ලැප්ටොප් එක සෙමින් "
              "ක්‍රියා කරයි\", මම එය පරීක්ෂා කරන්නම්.",
        "ta": "வணக்கம்! நான் Unstuck. உங்கள் லேப்டாப்பில் என்ன பிரச்சினை என்று சொல்லுங்கள், உதாரணமாக \"என் லேப்டாப் "
              "மெதுவாக உள்ளது\", நான் சரிபார்க்கிறேன்."},
    "chat.thanks": {
        "en": "You're welcome. If anything else is slowing you down, just tell me.",
        "si": "සතුටුයි. වෙනත් යමක් ඔබව පසුබට කරයි නම්, මට කියන්න.",
        "ta": "மகிழ்ச்சி. வேறு ஏதாவது உங்களைத் தாமதப்படுத்தினால், என்னிடம் சொல்லுங்கள்."},
    "chat.bye": {
        "en": "Goodbye! I'll be here if your laptop gives you trouble.",
        "si": "ගිහින් එන්න! ඔබේ ලැප්ටොප් එක කරදර කළොත් මම මෙහි සිටිමි.",
        "ta": "போய் வாருங்கள்! உங்கள் லேப்டாப் சிக்கல் தந்தால் நான் இங்கே இருப்பேன்."},
    "chat.help": {
        "en": "I check this laptop's CPU, memory, disk space and network, explain what I measured, and suggest one "
              "safe fix that runs only after you approve it. Then I measure again to see if it helped, and if it "
              "didn't, I can prepare an IT ticket with the evidence. Tell me what's wrong to start.",
        "si": "මම මෙම ලැප්ටොප් එකේ CPU, මතකය, තැටි ඉඩ සහ ජාලය පරීක්ෂා කර, මැනූ දේ පැහැදිලි කර, ඔබ අනුමත කළ පසුව "
              "පමණක් ක්‍රියාත්මක වන එක් ආරක්ෂිත විසඳුමක් යෝජනා කරමි. පසුව එය උපකාරී වූයේදැයි නැවත මනිමි; එසේ "
              "නොවූයේ නම්, සාක්ෂි සමඟ IT ටිකට්පතක් සකස් කළ හැක. ආරම්භ කිරීමට ගැටලුව කියන්න.",
        "ta": "இந்த லேப்டாப்பின் CPU, நினைவகம், வட்டு இடம் மற்றும் நெட்வொர்க்கைச் சரிபார்த்து, அளந்ததை விளக்கி, நீங்கள் "
              "அங்கீகரித்த பிறகு மட்டுமே இயங்கும் ஒரு பாதுகாப்பான தீர்வைப் பரிந்துரைக்கிறேன். பின்னர் அது உதவியதா என்று "
              "மீண்டும் அளக்கிறேன்; உதவவில்லை என்றால், சான்றுகளுடன் IT டிக்கெட்டைத் தயார் செய்யலாம். தொடங்க, என்ன "
              "பிரச்சினை என்று சொல்லுங்கள்."},
    "chat.prompt": {
        "en": "Tell me what's wrong with your laptop and I'll check it.",
        "si": "ඔබේ ලැප්ටොප් එකේ ගැටලුව කියන්න, මම එය පරීක්ෂා කරන්නම්.",
        "ta": "உங்கள் லேப்டாப்பில் என்ன பிரச்சினை என்று சொல்லுங்கள், நான் சரிபார்க்கிறேன்."},

    # ---------------------------------------------------------------- conversation
    "voice.ack": {"en": "I'll check your device performance.",
                  "si": "මම ඔබගේ උපාංගයේ ක්‍රියාකාරිත්වය පරීක්ෂා කරන්නම්.",
                  "ta": "உங்கள் சாதனத்தின் செயல்திறனை நான் சரிபார்க்கிறேன்."},
    # Short spoken answer after a diagnosis (the full explanation stays on screen).
    "voice.say.fix": {
        "en": "The likely cause is {factor}. I suggest: {action}. Press Approve on screen if you want me to do it.",
        "si": "විය හැකි හේතුව: {factor}. මගේ යෝජනාව: {action}. මා එය කළ යුතු නම් තිරයේ අනුමත කරන්න ඔබන්න.",
        "ta": "சாத்தியமான காரணம்: {factor}. என் பரிந்துரை: {action}. நான் அதைச் செய்ய வேண்டுமானால் திரையில் "
              "அங்கீகரி என்பதை அழுத்தவும்."},
    "voice.say.ticket": {
        "en": "The likely cause is {factor}. There's no safe automatic fix, but I can prepare an IT ticket for you "
              "on screen.",
        "si": "විය හැකි හේතුව: {factor}. ආරක්ෂිත ස්වයංක්‍රීය විසඳුමක් නැත, නමුත් මට තිරයේ ඔබ වෙනුවෙන් IT "
              "ටිකට්පතක් සකස් කළ හැක.",
        "ta": "சாத்தியமான காரணம்: {factor}. பாதுகாப்பான தானியங்கி தீர்வு இல்லை, ஆனால் திரையில் உங்களுக்காக IT "
              "டிக்கெட்டைத் தயாரிக்க முடியும்."},
    # Spoken while Unstuck is still busy with the last problem: what the user said is never dropped silently.
    "voice.busy": {
        "en": "I'm still checking your last problem. Please try again in a moment.",
        "si": "මම ඔබගේ පෙර ගැටලුව තවමත් පරීක්ෂා කරමින් සිටිමි. කරුණාකර මොහොතකින් නැවත උත්සාහ කරන්න.",
        "ta": "உங்கள் முந்தைய பிரச்சனையை இன்னும் சரிபார்த்துக்கொண்டிருக்கிறேன். சிறிது நேரத்தில் மீண்டும் முயற்சிக்கவும்."},
    # Spoken once when Voice mode opens (never during a red alert).
    "voice.greet": {"en": "Hi! How can I help you today?", "si": "ආයුබෝවන්! අද මම ඔබට උදව් කරන්නේ කෙසේද?",
                    "ta": "வணக்கம்! இன்று நான் உங்களுக்கு எப்படி உதவலாம்?"},
    "voice.greet.name": {"en": "Hi {name}! How can I help you today?",
                         "si": "ආයුබෝවන් {name}! අද මම ඔබට උදව් කරන්නේ කෙසේද?",
                         "ta": "வணக்கம் {name}! இன்று நான் உங்களுக்கு எப்படி உதவலாம்?"},
    "voice.message": {"en": "Voice message", "si": "හඬ පණිවිඩය", "ta": "குரல் செய்தி"},
    "voice.fix_shown": {
        "en": "Here is the fix I suggest. Review what it will do, then press APPROVE FIX. Nothing runs until you do.",
        "si": "මම යෝජනා කරන විසඳුම මෙයයි. එය කරන දේ සමාලෝචනය කර, පසුව විසඳුම අනුමත කරන්න ඔබන්න. ඔබ එසේ කරන "
              "තුරු කිසිවක් ක්‍රියාත්මක නොවේ.",
        "ta": "நான் பரிந்துரைக்கும் தீர்வு இது. அது என்ன செய்யும் என்பதைப் பார்த்து, பின்னர் தீர்வை அங்கீகரி என்பதை "
              "அழுத்தவும். நீங்கள் அழுத்தும் வரை எதுவும் இயங்காது."},
    "voice.fix_none": {
        "en": "There is no fix waiting yet. Tell me what's wrong and I'll check your laptop first.",
        "si": "තවම රැඳී සිටින විසඳුමක් නැත. ගැටලුව කුමක්දැයි කියන්න, මම මුලින්ම ඔබගේ ලැප්ටොප් එක පරීක්ෂා කරන්නම්.",
        "ta": "இன்னும் காத்திருக்கும் தீர்வு எதுவும் இல்லை. என்ன பிரச்சினை என்று சொல்லுங்கள், முதலில் உங்கள் "
              "லேப்டாப்பைச் சரிபார்க்கிறேன்."},
    "voice.fix_ticket": {
        "en": "There is no safe automatic fix for this. You can prepare an IT ticket with the evidence above.",
        "si": "මේ සඳහා ආරක්ෂිත ස්වයංක්‍රීය විසඳුමක් නැත. ඉහත සාක්ෂි සමඟ IT ටිකට්පතක් සකස් කළ හැක.",
        "ta": "இதற்கு பாதுகாப்பான தானியங்கி தீர்வு இல்லை. மேலே உள்ள சான்றுகளுடன் IT டிக்கெட்டைத் தயார் செய்யலாம்."},

    # ---------------------------------------------------------------- ticket offer
    "ticket.offer.title": {"en": "Hand this to IT", "si": "මෙය IT වෙත භාර දෙන්න", "ta": "இதை IT இடம் ஒப்படைக்கவும்"},
    "ticket.reason.unresolved": {
        "en": "The fix ran, but the measurements did not show improvement.",
        "si": "විසඳුම ක්‍රියාත්මක විය, නමුත් මිනුම්වල වැඩි දියුණුවක් නොපෙන්වයි.",
        "ta": "தீர்வு இயங்கியது, ஆனால் அளவீடுகளில் முன்னேற்றம் தெரியவில்லை."},
    "ticket.reason.inconclusive": {
        "en": "Unstuck couldn't confirm whether the fix helped.",
        "si": "විසඳුම උපකාරී වූයේද යන්න Unstuck හට තහවුරු කළ නොහැකි විය.",
        "ta": "தீர்வு உதவியதா என்பதை Unstuck ஆல் உறுதிப்படுத்த முடியவில்லை."},
    "ticket.reason.no_safe_fix": {
        "en": "There is no safe automatic fix for this.",
        "si": "මේ සඳහා ආරක්ෂිත ස්වයංක්‍රීය විසඳුමක් නැත.",
        "ta": "இதற்கு பாதுகாப்பான தானியங்கி தீர்வு இல்லை."},
    "ticket.reason.no_issue_detected": {
        "en": "Unstuck didn't measure a problem, but you may still be having one.",
        "si": "Unstuck ගැටලුවක් මැන්නේ නැත, නමුත් ඔබට තවමත් ගැටලුවක් තිබිය හැක.",
        "ta": "Unstuck எந்த பிரச்சினையையும் அளவிடவில்லை, ஆனால் உங்களுக்கு இன்னும் பிரச்சினை இருக்கலாம்."},
    "ticket.reason.insufficient_data": {
        "en": "Unstuck couldn't measure enough to diagnose this.",
        "si": "මෙය හඳුනා ගැනීමට ප්‍රමාණවත් මිනුම් Unstuck හට ලබා ගත නොහැකි විය.",
        "ta": "இதைக் கண்டறிய போதுமான அளவீடுகளை Unstuck ஆல் பெற முடியவில்லை."},
    "ticket.offer.body": {
        "en": "Prepare an IT ticket with the evidence Unstuck collected? It stays on this laptop as a draft until "
              "you copy or export it.",
        "si": "Unstuck එකතු කළ සාක්ෂි සමඟ IT ටිකට්පතක් සකස් කරන්නද? ඔබ එය පිටපත් කරන හෝ අපනයනය කරන තුරු එය "
              "කෙටුම්පතක් ලෙස මෙම ලැප්ටොප් එකේම රැඳේ.",
        "ta": "Unstuck சேகரித்த சான்றுகளுடன் IT டிக்கெட்டைத் தயார் செய்யவா? நீங்கள் நகலெடுக்கும் அல்லது ஏற்றுமதி "
              "செய்யும் வரை அது இந்த லேப்டாப்பில் வரைவாகவே இருக்கும்."},
    "ticket.offer.create": {"en": "Prepare IT ticket", "si": "IT ටිකට්පත සකසන්න", "ta": "IT டிக்கெட்டைத் தயார் செய்"},
    "ticket.offer.view": {"en": "View ticket", "si": "ටිකට්පත බලන්න", "ta": "டிக்கெட்டைப் பார்"},
    "ticket.offer.created": {
        "en": "Ticket {id} drafted ({fields} of {total} evidence fields). It has not been sent anywhere.",
        "si": "ටිකට්පත {id} සකස් කළා (සාක්ෂි ක්ෂේත්‍ර {total} න් {fields}). එය කොතැනකටවත් යවා නැත.",
        "ta": "டிக்கெட் {id} வரைவு செய்யப்பட்டது ({total} சான்று புலங்களில் {fields}). இது எங்கும் அனுப்பப்படவில்லை."},
    "ticket.offer.watching": {
        "en": "Unstuck will keep watching for this problem.",
        "si": "මෙම ගැටලුව සඳහා Unstuck දිගටම බලා සිටිනු ඇත.",
        "ta": "இந்தப் பிரச்சினையை Unstuck தொடர்ந்து கண்காணிக்கும்."},

    # ---------------------------------------------------------------- ticket interview
    "ticket.interview.progress": {"en": "Question {n} of {total}", "si": "ප්‍රශ්නය {n} / {total}",
                                  "ta": "கேள்வி {n} / {total}"},
    "ticket.interview.skip": {"en": "Skip", "si": "මඟ හරින්න", "ta": "தவிர்"},
    "ticket.interview.skip_all": {"en": "Skip questions", "si": "ප්‍රශ්න මඟ හරින්න", "ta": "கேள்விகளைத் தவிர்"},
    "ticket.interview.meter": {"en": "IT-ready: {n} of {total}", "si": "IT සූදානම: {total} න් {n}",
                               "ta": "IT தயார்நிலை: {total} இல் {n}"},
    "ticket.q.started": {"en": "When did this start?", "si": "මෙය ආරම්භ වූයේ කවදාද?",
                         "ta": "இது எப்போது தொடங்கியது?"},
    "ticket.a.started.just_now": {"en": "Just now", "si": "මේ දැන්ම", "ta": "இப்போதுதான்"},
    "ticket.a.started.earlier_today": {"en": "Earlier today", "si": "අද මුලදී", "ta": "இன்று முன்னதாக"},
    "ticket.a.started.this_week": {"en": "This week", "si": "මේ සතියේ", "ta": "இந்த வாரம்"},
    "ticket.a.started.longer_ago": {"en": "Longer ago", "si": "ඊට වඩා කලකට පෙර", "ta": "அதற்கும் முன்பு"},
    "ticket.q.impact": {"en": "How much is this affecting your work?", "si": "මෙය ඔබේ වැඩට කොතරම් බලපායිද?",
                        "ta": "இது உங்கள் வேலையை எவ்வளவு பாதிக்கிறது?"},
    "ticket.a.impact.cannot_work": {"en": "I can't work", "si": "මට වැඩ කරන්න බැහැ",
                                    "ta": "என்னால் வேலை செய்ய முடியவில்லை"},
    "ticket.a.impact.slowing_down": {"en": "It's slowing me down", "si": "එය මගේ වැඩ මන්දගාමී කරයි",
                                     "ta": "இது என் வேலையை மெதுவாக்குகிறது"},
    "ticket.a.impact.annoying": {"en": "It's annoying, but I can work",
                                 "si": "එය කරදරයක්, නමුත් මට වැඩ කළ හැක",
                                 "ta": "இது எரிச்சலூட்டுகிறது, ஆனால் வேலை செய்ய முடிகிறது"},
    "ticket.q.recurring": {"en": "Has this happened before?", "si": "මෙය මීට පෙර සිදු වී තිබේද?",
                           "ta": "இது முன்பு நடந்திருக்கிறதா?"},
    "ticket.a.recurring.first_time": {"en": "First time", "si": "පළමු වතාවයි", "ta": "இதுவே முதல் முறை"},
    "ticket.a.recurring.keeps_coming_back": {"en": "It keeps coming back", "si": "එය නැවත නැවත එනවා",
                                             "ta": "இது திரும்பத் திரும்ப வருகிறது"},
    "ticket.q.changed": {"en": "Did anything change just before it started?",
                         "si": "මෙය ආරම්භ වීමට මොහොතකට පෙර යමක් වෙනස් වුණාද?",
                         "ta": "இது தொடங்குவதற்கு சற்று முன் ஏதாவது மாறியதா?"},
    "ticket.a.changed.update": {"en": "An update (Windows or an app)", "si": "යාවත්කාලීනයක් (Windows හෝ යෙදුමක්)",
                                "ta": "ஒரு புதுப்பிப்பு (Windows அல்லது பயன்பாடு)"},
    "ticket.a.changed.new_app": {"en": "I installed a new app", "si": "මම නව යෙදුමක් ස්ථාපනය කළා",
                                 "ta": "நான் புதிய பயன்பாட்டை நிறுவினேன்"},
    "ticket.a.changed.network_or_place": {"en": "The network or my location changed",
                                          "si": "ජාලය හෝ මගේ ස්ථානය වෙනස් වුණා",
                                          "ta": "நெட்வொர்க் அல்லது என் இடம் மாறியது"},
    "ticket.a.changed.nothing_known": {"en": "Nothing that I know of", "si": "මම දන්නා කිසිවක් නැත",
                                       "ta": "எனக்குத் தெரிந்து எதுவும் இல்லை"},

    "voice.fix_done": {
        "en": "That fix has already been handled. Describe the problem again if it's still there.",
        "si": "එම විසඳුම දැනටමත් හසුරුවා ඇත. ගැටලුව තවමත් පවතී නම් එය නැවත විස්තර කරන්න.",
        "ta": "அந்த தீர்வு ஏற்கனவே கையாளப்பட்டது. பிரச்சினை இன்னும் இருந்தால் மீண்டும் விவரிக்கவும்."},

    # ---------------------------------------------------------------- states and preview
    "voice.speaking": {"en": "Speaking with {voice}…", "si": "{voice} මගින් කතා කරමින්…",
                       "ta": "{voice} மூலம் பேசுகிறது…"},
    "voice.caption": {"en": "English: {text}", "si": "ඉංග්‍රීසි: {text}", "ta": "ஆங்கிலம்: {text}"},
    "voice.stop": {"en": "Stop", "si": "නවත්වන්න", "ta": "நிறுத்து"},

    # ---------------------------------------------------------------- errors (typing always works)
    "voice.err.mic_permission": {
        "en": "Windows is blocking microphone access for desktop apps. Turn on \"Let desktop apps access your "
              "microphone\" in Windows Settings, or type your message.",
        "si": "Windows ඩෙස්ක්ටොප් යෙදුම්වලට මයික්‍රොෆෝනය අවහිර කරයි. Windows සැකසුම් තුළ එය සක්‍රිය කරන්න, නැතහොත් "
              "ඔබගේ පණිවිඩය ටයිප් කරන්න.",
        "ta": "Windows டெஸ்க்டாப் பயன்பாடுகளுக்கு மைக்ரோஃபோனைத் தடுக்கிறது. Windows அமைப்புகளில் அதை இயக்கவும், அல்லது "
              "உங்கள் செய்தியைத் தட்டச்சு செய்யவும்."},
    "voice.err.no_microphone": {
        "en": "No microphone was found. Connect one, or type your message.",
        "si": "මයික්‍රොෆෝනයක් හමු නොවීය. එකක් සම්බන්ධ කරන්න, නැතහොත් ඔබගේ පණිවිඩය ටයිප් කරන්න.",
        "ta": "மைக்ரோஃபோன் எதுவும் கிடைக்கவில்லை. ஒன்றை இணைக்கவும், அல்லது உங்கள் செய்தியைத் தட்டச்சு செய்யவும்."},
    "voice.err.mic_busy": {
        "en": "The microphone is being used by another app. Close it and retry, or type your message.",
        "si": "මයික්‍රොෆෝනය වෙනත් යෙදුමක් භාවිත කරයි. එය වසා නැවත උත්සාහ කරන්න, නැතහොත් ටයිප් කරන්න.",
        "ta": "மைக்ரோஃபோனை வேறொரு பயன்பாடு பயன்படுத்துகிறது. அதை மூடிவிட்டு மீண்டும் முயற்சிக்கவும், அல்லது "
              "தட்டச்சு செய்யவும்."},
    "voice.err.mic_failed": {
        "en": "The microphone could not be used ({detail}). You can type your message.",
        "si": "මයික්‍රොෆෝනය භාවිත කළ නොහැකි විය ({detail}). ඔබට පණිවිඩය ටයිප් කළ හැක.",
        "ta": "மைக்ரோஃபோனைப் பயன்படுத்த முடியவில்லை ({detail}). உங்கள் செய்தியைத் தட்டச்சு செய்யலாம்."},

    # ---------------------------------------------------------------- speech output
    "voice.no_voice": {
        "en": "No {language} voice is installed on this laptop, so replies are shown as text only.",
        "si": "මෙම ලැප්ටොප් එකේ {language} හඬක් ස්ථාපනය කර නැති බැවින් පිළිතුරු පෙළ ලෙස පමණක් පෙන්වයි.",
        "ta": "இந்த லேப்டாப்பில் {language} குரல் நிறுவப்படவில்லை, எனவே பதில்கள் உரையாக மட்டும் காட்டப்படும்."},
    "voice.tts_unavailable": {
        "en": "Spoken replies aren't available ({detail}), so replies are shown as text only.",
        "si": "කථන පිළිතුරු ලබා ගත නොහැක ({detail}), එබැවින් පිළිතුරු පෙළ ලෙස පමණක් පෙන්වයි.",
        "ta": "பேச்சு பதில்கள் கிடைக்கவில்லை ({detail}), எனவே பதில்கள் உரையாக மட்டும் காட்டப்படும்."},

    # ---------------------------------------------------------------- Gemini investigation agent
    "agent.thinking": {"en": "Investigating…", "si": "පරීක්ෂා කරමින්…", "ta": "ஆராய்கிறது…"},
    "agent.step.get_health_summary": {
        "en": "Checked the current CPU, memory, disk and network readings",
        "si": "දැනට පවතින CPU, මතකය, තැටිය සහ ජාල මිනුම් පරීක්ෂා කළා",
        "ta": "தற்போதைய CPU, நினைவகம், வட்டு மற்றும் நெட்வொர்க் அளவீடுகளைச் சரிபார்த்தது"},
    "agent.step.get_metric_history": {
        "en": "Looked at CPU or memory use over the last few minutes",
        "si": "පසුගිය මිනිත්තු කිහිපය තුළ CPU හෝ මතක භාවිතය බැලුවා",
        "ta": "கடந்த சில நிமிடங்களில் CPU அல்லது நினைவக பயன்பாட்டைப் பார்த்தது"},
    "agent.step.get_top_processes": {
        "en": "Looked at the busiest apps",
        "si": "වැඩිපුරම කාර්යබහුල යෙදුම් බැලුවා",
        "ta": "அதிகம் இயங்கும் பயன்பாடுகளைப் பார்த்தது"},
    "agent.step.get_disk_details": {
        "en": "Checked free disk space, old temporary files and the Recycle Bin",
        "si": "නිදහස් තැටි ඉඩ, පැරණි තාවකාලික ගොනු සහ Recycle Bin පරීක්ෂා කළා",
        "ta": "காலியான வட்டு இடம், பழைய தற்காலிகக் கோப்புகள் மற்றும் Recycle Bin ஐச் சரிபார்த்தது"},
    "agent.step.check_network": {
        "en": "Checked the internet connection",
        "si": "අන්තර්ජාල සම්බන්ධතාවය පරීක්ෂා කළා",
        "ta": "இணைய இணைப்பைச் சரிபார்த்தது"},
    "agent.step.get_startup_apps": {
        "en": "Checked apps that start with Windows",
        "si": "Windows සමඟ ආරම්භ වන යෙදුම් පරීක්ෂා කළා",
        "ta": "Windows உடன் தொடங்கும் பயன்பாடுகளைச் சரிபார்த்தது"},
    "agent.step.get_recent_updates": {
        "en": "Checked recently installed Windows updates",
        "si": "මෑතකදී ස්ථාපනය කළ Windows යාවත්කාලීන කිරීම් පරීක්ෂා කළා",
        "ta": "சமீபத்தில் நிறுவப்பட்ட Windows புதுப்பிப்புகளைச் சரிபார்த்தது"},
    "agent.step.get_uptime": {
        "en": "Checked how long the laptop has been running since it started",
        "si": "ලැප්ටොප් එක ආරම්භ කළ දා සිට කොපමණ කාලයක් ක්‍රියාත්මකදැයි පරීක්ෂා කළා",
        "ta": "லேப்டாப் தொடங்கியதிலிருந்து எவ்வளவு நேரம் இயங்குகிறது என்று சரிபார்த்தது"},
    "agent.step.run_rules": {
        "en": "Compared the readings with Unstuck's built-in rules",
        "si": "මිනුම් Unstuck හි ඇතුළත් නීති සමඟ සංසන්දනය කළා",
        "ta": "அளவீடுகளை Unstuck இன் உள்ளமைந்த விதிகளுடன் ஒப்பிட்டது"},
    "agent.step.propose_fix": {
        "en": "Checked that the suggested fix is safe",
        "si": "යෝජිත විසඳුම ආරක්ෂිතදැයි පරීක්ෂා කළා",
        "ta": "பரிந்துரைத்த தீர்வு பாதுகாப்பானதா என்று சரிபார்த்தது"},
    "agent.fallback": {
        "en": "The Gemini agent couldn't finish ({reason}); showing the rule-based diagnosis.",
        "si": "Gemini නියෝජිතයාට අවසන් කළ නොහැකි විය ({reason}); නීති මත පදනම් වූ රෝග විනිශ්චය පෙන්වයි.",
        "ta": "Gemini முகவரால் முடிக்க முடியவில்லை ({reason}); விதி அடிப்படையிலான கண்டறிதல் காட்டப்படுகிறது."},
    # Short reasons for agent.fallback (never exception text).
    "agent.reason.timeout": {"en": "it took too long", "si": "එයට වැඩි කාලයක් ගත විය",
                             "ta": "அதிக நேரம் எடுத்தது"},
    "agent.reason.limit": {"en": "it reached its step limit", "si": "එය පියවර සීමාවට ළඟා විය",
                           "ta": "அது படி வரம்பை அடைந்தது"},
    "agent.reason.budget": {"en": "today's budget is used up", "si": "අද අයවැය අවසන්",
                            "ta": "இன்றைய வரம்பு தீர்ந்துவிட்டது"},
    "agent.reason.rejected": {"en": "its answer didn't pass Unstuck's checks",
                              "si": "එහි පිළිතුර Unstuck හි පරීක්ෂාවන් සමත් නොවීය",
                              "ta": "அதன் பதில் Unstuck இன் சரிபார்ப்புகளில் தேறவில்லை"},
    "agent.reason.error": {"en": "Gemini didn't give a usable answer",
                           "si": "Gemini භාවිත කළ හැකි පිළිතුරක් ලබා දුන්නේ නැත",
                           "ta": "Gemini பயன்படுத்தக்கூடிய பதிலை அளிக்கவில்லை"},
    "agent.budget": {
        "en": "Today's Gemini agent budget is used up; using the built-in rules until tomorrow.",
        "si": "අද දිනයේ Gemini නියෝජිත අයවැය අවසන්; හෙට දක්වා ඇතුළත් නීති භාවිත කරයි.",
        "ta": "இன்றைய Gemini முகவர் வரம்பு தீர்ந்துவிட்டது; நாளை வரை உள்ளமைந்த விதிகள் பயன்படுத்தப்படும்."},
    # Shown above the background agent's step list when a red alert's prepared card opens in the chat.
    "agent.background_intro": {
        "en": "While the laptop was in the red, the Gemini agent looked into it:",
        "si": "ලැප්ටොප් එක රතු තත්ත්වයේ තිබියදී, Gemini නියෝජිතයා එය පරීක්ෂා කළා:",
        "ta": "லேப்டாப் சிவப்பு நிலையில் இருந்தபோது, Gemini முகவர் அதை ஆராய்ந்தது:"},
    # Said by Gemini Live (Voice mode) in place of a real app name while process-name sharing is off: the
    # name itself stays on screen.
    "voice.app_phrase": {
        "en": "the app shown on screen",
        "si": "තිරයේ පෙන්වන යෙදුම",
        "ta": "திரையில் காட்டப்படும் செயலி"},
}
