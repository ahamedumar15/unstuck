"""Translations for the voice assistant: states, transcript preview, errors and spoken replies.

Sinhala and Tamil were written for this prototype; have native speakers review them.
"""

from __future__ import annotations

VOICE_MESSAGES: dict[str, dict[str, str]] = {
    "voice.lang.en": {"en": "English", "si": "ඉංග්‍රීසි", "ta": "ஆங்கிலம்"},
    "voice.lang.si": {"en": "Sinhala", "si": "සිංහල", "ta": "சிங்களம்"},
    "voice.lang.ta": {"en": "Tamil", "si": "දෙමළ", "ta": "தமிழ்"},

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
    # Voice messages are sent without review; a doubtful transcript is not sent at all.
    "voice.unclear": {
        "en": "Sorry, I didn't catch that. Please try again, or type it.",
        "si": "සමාවන්න, මට එය හරියට ඇසුණේ නැත. කරුණාකර නැවත උත්සාහ කරන්න, නැතහොත් ටයිප් කරන්න.",
        "ta": "மன்னிக்கவும், எனக்கு அது சரியாகப் புரியவில்லை. மீண்டும் முயற்சிக்கவும், அல்லது தட்டச்சு செய்யவும்."},
    # Spoken while Unstuck is still busy with the last problem: what the user said is never dropped silently.
    "voice.busy": {
        "en": "I'm still checking your last problem. Please try again in a moment.",
        "si": "මම ඔබගේ පෙර ගැටලුව තවමත් පරීක්ෂා කරමින් සිටිමි. කරුණාකර මොහොතකින් නැවත උත්සාහ කරන්න.",
        "ta": "உங்கள் முந்தைய பிரச்சனையை இன்னும் சரிபார்த்துக்கொண்டிருக்கிறேன். சிறிது நேரத்தில் மீண்டும் முயற்சிக்கவும்."},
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
    "voice.fix_done": {
        "en": "That fix has already been handled. Describe the problem again if it's still there.",
        "si": "එම විසඳුම දැනටමත් හසුරුවා ඇත. ගැටලුව තවමත් පවතී නම් එය නැවත විස්තර කරන්න.",
        "ta": "அந்த தீர்வு ஏற்கனவே கையாளப்பட்டது. பிரச்சினை இன்னும் இருந்தால் மீண்டும் விவரிக்கவும்."},

    # ---------------------------------------------------------------- states and preview
    "voice.listening": {"en": "Listening… speak now", "si": "සවන් දෙමින්… දැන් කතා කරන්න",
                        "ta": "கேட்கிறது… இப்போது பேசுங்கள்"},
    "voice.transcribing": {"en": "Turning your speech into text with {engine}…",
                           "si": "{engine} මගින් ඔබගේ කථනය පෙළට හරවමින්…",
                           "ta": "{engine} மூலம் உங்கள் பேச்சை உரையாக மாற்றுகிறது…"},
    "voice.speaking": {"en": "Speaking with {voice}…", "si": "{voice} මගින් කතා කරමින්…",
                       "ta": "{voice} மூலம் பேசுகிறது…"},
    "voice.caption": {"en": "English: {text}", "si": "ඉංග්‍රීසි: {text}", "ta": "ஆங்கிலம்: {text}"},
    "voice.retry": {"en": "Retry", "si": "නැවත උත්සාහ කරන්න", "ta": "மீண்டும் முயற்சி"},
    "voice.discard": {"en": "Discard", "si": "ඉවත් කරන්න", "ta": "நிராகரி"},
    "voice.stop": {"en": "Stop", "si": "නවත්වන්න", "ta": "நிறுத்து"},
    "voice.type_instead": {"en": "Type instead", "si": "ඒ වෙනුවට ටයිප් කරන්න", "ta": "பதிலாக தட்டச்சு செய்"},

    # ---------------------------------------------------------------- notes on a transcript
    "voice.note.experimental": {
        "en": "{language} speech recognition is experimental on this laptop: check the text before sending.",
        "si": "මෙම ලැප්ටොප් එකේ {language} කථන හඳුනාගැනීම පර්යේෂණාත්මකයි: යැවීමට පෙර පෙළ පරීක්ෂා කරන්න.",
        "ta": "இந்த லேப்டாப்பில் {language} பேச்சு அறிதல் சோதனை நிலையில் உள்ளது: அனுப்பும் முன் உரையைச் சரிபார்க்கவும்."},
    "voice.note.wrong_script": {
        "en": "The recogniser did not return {language} script, so the text may be wrong. Retry or type.",
        "si": "හඳුනාගැනීම {language} අක්ෂර ලබා නොදුන් බැවින් පෙළ වැරදි විය හැක. නැවත උත්සාහ කරන්න හෝ ටයිප් කරන්න.",
        "ta": "அறிதல் {language} எழுத்துகளைத் தரவில்லை, எனவே உரை தவறாக இருக்கலாம். மீண்டும் முயற்சிக்கவும் அல்லது "
              "தட்டச்சு செய்யவும்."},
    "voice.note.low_confidence": {
        "en": "The recogniser was not confident about this. Check the text.",
        "si": "හඳුනාගැනීමට මේ ගැන විශ්වාසයක් නොතිබුණි. පෙළ පරීක්ෂා කරන්න.",
        "ta": "அறிதலுக்கு இதில் நம்பிக்கை இல்லை. உரையைச் சரிபார்க்கவும்."},
    "voice.note.live_fallback": {
        "en": "Gemini Live was not available ({reason}); transcribed on this laptop instead.",
        "si": "Gemini Live ලබා ගත නොහැකි විය ({reason}); ඒ වෙනුවට මෙම ලැප්ටොප් එකේ පෙළට හැරවිණි.",
        "ta": "Gemini Live கிடைக்கவில்லை ({reason}); பதிலாக இந்த லேப்டாப்பில் உரையாக மாற்றப்பட்டது."},
    "voice.note.no_caption": {
        "en": "No English caption: this recogniser can't translate.",
        "si": "ඉංග්‍රීසි උපසිරැසියක් නැත: මෙම හඳුනාගැනීමට පරිවර්තනය කළ නොහැක.",
        "ta": "ஆங்கில வசனம் இல்லை: இந்த அறிதலால் மொழிபெயர்க்க முடியாது."},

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
    "voice.err.too_short": {
        "en": "That was too short to understand. Speak a little longer and retry.",
        "si": "එය තේරුම් ගැනීමට ඉතා කෙටි විය. තව ටිකක් කතා කර නැවත උත්සාහ කරන්න.",
        "ta": "புரிந்துகொள்ள அது மிகவும் குறுகியது. இன்னும் கொஞ்சம் பேசி மீண்டும் முயற்சிக்கவும்."},
    "voice.err.silence": {
        "en": "No speech was heard. Check that the right microphone is selected in Windows, then retry.",
        "si": "කථනයක් ඇසුණේ නැත. Windows තුළ නිවැරදි මයික්‍රොෆෝනය තෝරා ඇත්දැයි පරීක්ෂා කර නැවත උත්සාහ කරන්න.",
        "ta": "பேச்சு எதுவும் கேட்கவில்லை. Windows இல் சரியான மைக்ரோஃபோன் தேர்ந்தெடுக்கப்பட்டுள்ளதா எனச் சரிபார்த்து "
              "மீண்டும் முயற்சிக்கவும்."},
    "voice.err.stt_unavailable": {
        "en": "Speech recognition isn't set up on this laptop ({detail}). Please type; everything else works the same.",
        "si": "මෙම ලැප්ටොප් එකේ කථන හඳුනාගැනීම සකසා නැත ({detail}). කරුණාකර ටයිප් කරන්න; අනෙක් සියල්ල එලෙසම "
              "ක්‍රියා කරයි.",
        "ta": "இந்த லேப்டாப்பில் பேச்சு அறிதல் அமைக்கப்படவில்லை ({detail}). தயவுசெய்து தட்டச்சு செய்யவும்; மற்ற "
              "அனைத்தும் அப்படியே செயல்படும்."},
    "voice.err.stt_failed": {
        "en": "Speech recognition failed ({detail}). Retry, or type your message.",
        "si": "කථන හඳුනාගැනීම අසාර්ථක විය ({detail}). නැවත උත්සාහ කරන්න, නැතහොත් ටයිප් කරන්න.",
        "ta": "பேச்சு அறிதல் தோல்வியடைந்தது ({detail}). மீண்டும் முயற்சிக்கவும், அல்லது தட்டச்சு செய்யவும்."},
    "voice.err.empty": {
        "en": "No words were recognised. Retry, or type your message.",
        "si": "වචන කිසිවක් හඳුනා නොගැනිණි. නැවත උත්සාහ කරන්න, නැතහොත් ටයිප් කරන්න.",
        "ta": "எந்த வார்த்தையும் அறியப்படவில்லை. மீண்டும் முயற்சிக்கவும், அல்லது தட்டச்சு செய்யவும்."},

    # ---------------------------------------------------------------- speech output
    "voice.no_voice": {
        "en": "No {language} voice is installed on this laptop, so replies are shown as text only.",
        "si": "මෙම ලැප්ටොප් එකේ {language} හඬක් ස්ථාපනය කර නැති බැවින් පිළිතුරු පෙළ ලෙස පමණක් පෙන්වයි.",
        "ta": "இந்த லேப்டாப்பில் {language} குரல் நிறுவப்படவில்லை, எனவே பதில்கள் உரையாக மட்டும் காட்டப்படும்."},
    "voice.tts_unavailable": {
        "en": "Spoken replies aren't available ({detail}), so replies are shown as text only.",
        "si": "කථන පිළිතුරු ලබා ගත නොහැක ({detail}), එබැවින් පිළිතුරු පෙළ ලෙස පමණක් පෙන්වයි.",
        "ta": "பேச்சு பதில்கள் கிடைக்கவில்லை ({detail}), எனவே பதில்கள் உரையாக மட்டும் காட்டப்படும்."},
}
