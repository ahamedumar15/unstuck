"""Translations for verification verdicts, explanations, timelines and productivity.

Measured values are inserted as parameters, so translation never changes a number.
Sinhala and Tamil were written for this prototype; have native speakers review them.
"""

from __future__ import annotations

VERIFICATION_MESSAGES: dict[str, dict[str, str]] = {
    # ---------------------------------------------------------------- verdicts
    "verdict.improved": {"en": "Improved", "si": "වැඩි දියුණු විය", "ta": "மேம்பட்டது"},
    "verdict.unresolved": {"en": "Unresolved", "si": "විසඳී නැත", "ta": "தீரவில்லை"},
    "verdict.inconclusive": {"en": "Inconclusive", "si": "නිශ්චිත නැත", "ta": "முடிவில்லை"},
    "verdict.not_run": {"en": "Not verified", "si": "තහවුරු කර නැත", "ta": "சரிபார்க்கப்படவில்லை"},

    # ---------------------------------------------------------------- panel
    "verify.title": {"en": "Verification", "si": "තහවුරු කිරීම", "ta": "சரிபார்ப்பு"},
    "verify.measuring": {"en": "Measuring your laptop for {seconds} s after the fix…",
                         "si": "විසඳුමෙන් පසු තත්පර {seconds} ක් ඔබගේ ලැප්ටොප් එක මනිමින්…",
                         "ta": "தீர்வுக்குப் பிறகு {seconds} விநாடிகள் உங்கள் லேப்டாப்பை அளவிடுகிறது…"},
    "verify.pill_measuring": {"en": "Measuring", "si": "මනිමින්", "ta": "அளவிடுகிறது"},
    "verify.metric": {"en": "Measurement", "si": "මිනුම", "ta": "அளவீடு"},
    "verify.before": {"en": "Before", "si": "පෙර", "ta": "முன்"},
    "verify.after": {"en": "After", "si": "පසු", "ta": "பின்"},
    "verify.difference": {"en": "Difference", "si": "වෙනස", "ta": "வேறுபாடு"},
    "verify.timeline": {"en": "Timeline", "si": "කාලරේඛාව", "ta": "காலவரிசை"},
    "verify.why": {"en": "What the measurements show", "si": "මිනුම් පෙන්වන දේ", "ta": "அளவீடுகள் காட்டுவது"},
    "verify.not_run.needs_user": {
        "en": "Not verified: the fix stopped before it changed anything.",
        "si": "තහවුරු කර නැත: විසඳුම කිසිවක් වෙනස් කිරීමට පෙර නතර විය.",
        "ta": "சரிபார்க்கப்படவில்லை: தீர்வு எதையும் மாற்றுவதற்கு முன் நின்றது."},
    "verify.failed": {"en": "Verification could not finish: {error}",
                      "si": "තහවුරු කිරීම අවසන් කළ නොහැකි විය: {error}",
                      "ta": "சரிபார்ப்பை முடிக்க முடியவில்லை: {error}"},

    # ---------------------------------------------------------------- timeline
    "tl.before": {"en": "Measured before the fix: {count} samples over {seconds} s",
                  "si": "විසඳුමට පෙර මැනීම: තත්පර {seconds} ක් තුළ සාම්පල {count}",
                  "ta": "தீர்வுக்கு முன் அளவீடு: {seconds} விநாடிகளில் {count} மாதிரிகள்"},
    "tl.executed": {"en": "Fix ran: {status}", "si": "විසඳුම ක්‍රියාත්මක විය: {status}",
                    "ta": "தீர்வு இயங்கியது: {status}"},
    "tl.observing": {"en": "Measuring after the fix: {elapsed} of {seconds} s",
                     "si": "විසඳුමෙන් පසු මැනීම: තත්පර {seconds} න් {elapsed}",
                     "ta": "தீர்வுக்குப் பின் அளவீடு: {seconds} இல் {elapsed} விநாடிகள்"},
    "tl.extended": {"en": "Waiting up to {seconds} s more for enough measurements",
                    "si": "ප්‍රමාණවත් මිනුම් සඳහා තවත් තත්පර {seconds} ක් දක්වා රැඳී සිටිමින්",
                    "ta": "போதுமான அளவீடுகளுக்காக மேலும் {seconds} விநாடிகள் வரை காத்திருக்கிறது"},
    "tl.early": {"en": "Clear improvement measured after {seconds} s, so measuring stopped early",
                 "si": "තත්පර {seconds} කට පසු පැහැදිලි වැඩි දියුණුවක් මනින ලද බැවින් මැනීම කලින් නැවැත්විණි",
                 "ta": "{seconds} விநாடிகளுக்குப் பின் தெளிவான முன்னேற்றம் அளவிடப்பட்டதால் அளவீடு முன்கூட்டியே நிறுத்தப்பட்டது"},
    "tl.after": {"en": "Measured after the fix: {count} samples over {seconds} s",
                 "si": "විසඳුමෙන් පසු මැනීම: තත්පර {seconds} ක් තුළ සාම්පල {count}",
                 "ta": "தீர்வுக்குப் பின் அளவீடு: {seconds} விநாடிகளில் {count} மாதிரிகள்"},
    "tl.verdict": {"en": "Verdict: {verdict}", "si": "නිගමනය: {verdict}", "ta": "தீர்ப்பு: {verdict}"},

    # ---------------------------------------------------------------- metric labels and values
    "metric.cpu": {"en": "Average CPU use", "si": "සාමාන්‍ය CPU භාවිතය", "ta": "சராசரி CPU பயன்பாடு"},
    "metric.memory": {"en": "Memory in use", "si": "භාවිතයේ ඇති මතකය", "ta": "பயன்பாட்டில் உள்ள நினைவகம்"},
    "metric.memory_gb": {"en": "Memory used", "si": "භාවිත මතකය", "ta": "பயன்படுத்திய நினைவகம்"},
    "metric.target_running": {"en": "{name} running", "si": "{name} ක්‍රියාත්මකද", "ta": "{name} இயங்குகிறதா"},
    "metric.target_memory": {"en": "{name} memory", "si": "{name} මතකය", "ta": "{name} நினைவகம்"},
    "metric.target_cpu": {"en": "{name} CPU", "si": "{name} CPU", "ta": "{name} CPU"},
    "metric.disk_free": {"en": "Free space on {mount}", "si": "{mount} හි නිදහස් ඉඩ", "ta": "{mount} இல் காலி இடம்"},
    "metric.latency": {"en": "Connection latency (median)", "si": "සම්බන්ධතා ප්‍රමාදය (මධ්‍යස්ථ)",
                       "ta": "இணைப்பு தாமதம் (இடைநிலை)"},
    "metric.failures": {"en": "Failed connection attempts", "si": "අසාර්ථක සම්බන්ධතා උත්සාහයන්",
                        "ta": "தோல்வியுற்ற இணைப்பு முயற்சிகள்"},
    "metric.connectivity": {"en": "Checks that reached the internet", "si": "අන්තර්ජාලයට ළඟා වූ පරීක්ෂා",
                            "ta": "இணையத்தை அடைந்த சோதனைகள்"},
    "val.running": {"en": "Running", "si": "ක්‍රියාත්මකයි", "ta": "இயங்குகிறது"},
    "val.exited": {"en": "Exited", "si": "වැසී ඇත", "ta": "மூடப்பட்டது"},
    "val.none": {"en": "—", "si": "—", "ta": "—"},
    "unit.points": {"en": "pts", "si": "ලකුණු", "ta": "புள்ளிகள்"},
    "phase.before": {"en": "before the fix", "si": "විසඳුමට පෙර", "ta": "தீர்வுக்கு முன்"},
    "phase.after": {"en": "after the fix", "si": "විසඳුමෙන් පසු", "ta": "தீர்வுக்குப் பின்"},
    "quality.good": {"en": "good", "si": "හොඳයි", "ta": "நன்று"},
    "quality.limited": {"en": "limited", "si": "සීමිතයි", "ta": "வரையறுக்கப்பட்டது"},
    "quality.poor": {"en": "too few samples", "si": "සාම්පල ඉතා අඩුයි", "ta": "மிகக் குறைவான மாதிரிகள்"},

    # ---------------------------------------------------------------- explanations: CPU
    "exp.cpu.improved": {
        "en": "Average CPU use fell from {before}% to {after}% ({n} samples over {seconds} s after the fix).",
        "si": "සාමාන්‍ය CPU භාවිතය {before}% සිට {after}% දක්වා අඩු විය (විසඳුමෙන් පසු තත්පර {seconds} ක් තුළ සාම්පල {n}).",
        "ta": "சராசரி CPU பயன்பாடு {before}% இலிருந்து {after}% ஆகக் குறைந்தது (தீர்வுக்குப் பின் {seconds} விநாடிகளில் {n} மாதிரிகள்)."},
    "exp.cpu.unresolved": {
        "en": "Average CPU use is still {after}% (it was {before}%), so the slowdown has probably not gone away.",
        "si": "සාමාන්‍ය CPU භාවිතය තවමත් {after}% කි (එය {before}% විය), එබැවින් මන්දගාමී බව බොහෝ විට තවම පවතී.",
        "ta": "சராசரி CPU பயன்பாடு இன்னும் {after}% (முன்பு {before}%), எனவே மந்தநிலை பெரும்பாலும் இன்னும் நீங்கவில்லை."},
    "exp.cpu.worse": {
        "en": "Average CPU use rose from {before}% to {after}% after the fix.",
        "si": "විසඳුමෙන් පසු සාමාන්‍ය CPU භාවිතය {before}% සිට {after}% දක්වා ඉහළ ගියේය.",
        "ta": "தீர்வுக்குப் பின் சராசரி CPU பயன்பாடு {before}% இலிருந்து {after}% ஆக உயர்ந்தது."},
    "exp.cpu.not_relevant": {
        "en": "The processor was not busy before the fix ({before}% average), so these measurements can't show "
              "whether the fix helped.",
        "si": "විසඳුමට පෙර ප්‍රොසෙසරය කාර්යබහුල නොවීය (සාමාන්‍යය {before}%), එබැවින් විසඳුම උපකාරී වූයේද යන්න මෙම "
              "මිනුම්වලින් පෙන්විය නොහැක.",
        "ta": "தீர்வுக்கு முன் செயலி பரபரப்பாக இல்லை (சராசரி {before}%), எனவே தீர்வு உதவியதா என்பதை இந்த அளவீடுகளால் "
              "காட்ட முடியாது."},
    # ---------------------------------------------------------------- explanations: memory
    "exp.memory.improved": {
        "en": "Memory in use fell from {before}% to {after}% (about {gb} GB released).",
        "si": "භාවිතයේ ඇති මතකය {before}% සිට {after}% දක්වා අඩු විය (GB {gb} පමණ නිදහස් විය).",
        "ta": "பயன்பாட்டில் உள்ள நினைவகம் {before}% இலிருந்து {after}% ஆகக் குறைந்தது (சுமார் {gb} GB விடுவிக்கப்பட்டது)."},
    "exp.memory.unresolved": {
        "en": "Memory in use is still {after}% (it was {before}%).",
        "si": "භාවිතයේ ඇති මතකය තවමත් {after}% කි (එය {before}% විය).",
        "ta": "பயன்பாட்டில் உள்ள நினைவகம் இன்னும் {after}% (முன்பு {before}%)."},
    "exp.memory.worse": {
        "en": "Memory in use rose from {before}% to {after}% after the fix.",
        "si": "විසඳුමෙන් පසු භාවිතයේ ඇති මතකය {before}% සිට {after}% දක්වා ඉහළ ගියේය.",
        "ta": "தீர்வுக்குப் பின் பயன்பாட்டில் உள்ள நினைவகம் {before}% இலிருந்து {after}% ஆக உயர்ந்தது."},
    "exp.memory.not_relevant": {
        "en": "Memory was not under pressure before the fix ({before}% in use), so these measurements can't show "
              "whether memory was the problem.",
        "si": "විසඳුමට පෙර මතකය පීඩනයට ලක්ව නොතිබුණි ({before}% භාවිතයේ), එබැවින් ගැටලුව මතකය ද යන්න මෙම "
              "මිනුම්වලින් පෙන්විය නොහැක.",
        "ta": "தீர்வுக்கு முன் நினைவகம் அழுத்தத்தில் இல்லை ({before}% பயன்பாட்டில்), எனவே பிரச்சினை நினைவகமா என்பதை "
              "இந்த அளவீடுகளால் காட்ட முடியாது."},
    # ---------------------------------------------------------------- explanations: disk
    "exp.disk.improved": {
        "en": "Free space on {mount} rose from {before} GB to {after} GB: {recovered} GB recovered.",
        "si": "{mount} හි නිදහස් ඉඩ GB {before} සිට GB {after} දක්වා වැඩි විය: GB {recovered} ක් නැවත ලැබුණි.",
        "ta": "{mount} இல் காலி இடம் {before} GB இலிருந்து {after} GB ஆக உயர்ந்தது: {recovered} GB மீட்கப்பட்டது."},
    "exp.disk.unresolved": {
        "en": "Free space on {mount} did not increase meaningfully ({before} GB before, {after} GB after).",
        "si": "{mount} හි නිදහස් ඉඩ අර්ථවත් ලෙස වැඩි නොවීය (පෙර GB {before}, පසු GB {after}).",
        "ta": "{mount} இல் காலி இடம் குறிப்பிடத்தக்க அளவில் அதிகரிக்கவில்லை (முன் {before} GB, பின் {after} GB)."},
    "exp.disk.worse": {
        "en": "Free space on {mount} dropped from {before} GB to {after} GB while measuring.",
        "si": "මනින අතරතුර {mount} හි නිදහස් ඉඩ GB {before} සිට GB {after} දක්වා අඩු විය.",
        "ta": "அளவிடும்போது {mount} இல் காலி இடம் {before} GB இலிருந்து {after} GB ஆகக் குறைந்தது."},
    "exp.disk.no_drive": {
        "en": "The drive the fix acted on could not be measured.",
        "si": "විසඳුම ක්‍රියා කළ ධාවකය මැනිය නොහැකි විය.",
        "ta": "தீர்வு செயல்பட்ட இயக்ககத்தை அளவிட முடியவில்லை."},
    # ---------------------------------------------------------------- explanations: network
    "exp.network.restored": {
        "en": "The connection works again: {ok} of {n} checks after the fix reached the internet "
              "(before the fix: {bad_before} of {n_before} failed).",
        "si": "සම්බන්ධතාවය නැවත ක්‍රියා කරයි: විසඳුමෙන් පසු පරීක්ෂා {n} න් {ok} ක් අන්තර්ජාලයට ළඟා විය "
              "(විසඳුමට පෙර: {n_before} න් {bad_before} ක් අසාර්ථක විය).",
        "ta": "இணைப்பு மீண்டும் செயல்படுகிறது: தீர்வுக்குப் பின் {n} சோதனைகளில் {ok} இணையத்தை அடைந்தன "
              "(தீர்வுக்கு முன்: {n_before} இல் {bad_before} தோல்வியடைந்தன)."},
    "exp.network.improved": {
        "en": "The connection improved: median latency {before} ms → {after} ms, failed connection attempts "
              "{fb}% → {fa}% ({n} checks after the fix).",
        "si": "සම්බන්ධතාවය වැඩි දියුණු විය: මධ්‍යස්ථ ප්‍රමාදය ms {before} → ms {after}, අසාර්ථක සම්බන්ධතා උත්සාහයන් "
              "{fb}% → {fa}% (විසඳුමෙන් පසු පරීක්ෂා {n}).",
        "ta": "இணைப்பு மேம்பட்டது: இடைநிலை தாமதம் {before} ms → {after} ms, தோல்வியுற்ற இணைப்பு முயற்சிகள் "
              "{fb}% → {fa}% (தீர்வுக்குப் பின் {n} சோதனைகள்)."},
    "exp.network.unresolved": {
        "en": "The connection did not improve: median latency {before} ms → {after} ms, failed connection attempts "
              "{fb}% → {fa}% ({n} checks after the fix).",
        "si": "සම්බන්ධතාවය වැඩි දියුණු නොවීය: මධ්‍යස්ථ ප්‍රමාදය ms {before} → ms {after}, අසාර්ථක සම්බන්ධතා උත්සාහයන් "
              "{fb}% → {fa}% (විසඳුමෙන් පසු පරීක්ෂා {n}).",
        "ta": "இணைப்பு மேம்படவில்லை: இடைநிலை தாமதம் {before} ms → {after} ms, தோல்வியுற்ற இணைப்பு முயற்சிகள் "
              "{fb}% → {fa}% (தீர்வுக்குப் பின் {n} சோதனைகள்)."},
    "exp.network.offline": {
        "en": "The internet is still unreachable: {bad} of {n} checks after the fix failed.",
        "si": "අන්තර්ජාලයට තවමත් ළඟා විය නොහැක: විසඳුමෙන් පසු පරීක්ෂා {n} න් {bad} ක් අසාර්ථක විය.",
        "ta": "இணையத்தை இன்னும் அடைய முடியவில்லை: தீர்வுக்குப் பின் {n} சோதனைகளில் {bad} தோல்வியடைந்தன."},
    "exp.network.not_relevant": {
        "en": "No network problem was measured just before the fix, so these checks can't show whether it helped.",
        "si": "විසඳුමට මොහොතකට පෙර ජාල ගැටලුවක් මනින ලද්දේ නැත, එබැවින් එය උපකාරී වූයේද යන්න මෙම පරීක්ෂාවලින් "
              "පෙන්විය නොහැක.",
        "ta": "தீர்வுக்கு சற்று முன் எந்த நெட்வொர்க் பிரச்சினையும் அளவிடப்படவில்லை, எனவே அது உதவியதா என்பதை இந்த "
              "சோதனைகளால் காட்ட முடியாது."},
    "exp.network.disabled": {
        "en": "Network checks are turned off in Settings, so the connection could not be measured.",
        "si": "ජාල පරීක්ෂා සැකසුම් තුළ අක්‍රිය කර ඇති බැවින් සම්බන්ධතාවය මැනිය නොහැකි විය.",
        "ta": "அமைப்புகளில் நெட்வொர்க் சோதனைகள் அணைக்கப்பட்டுள்ளதால் இணைப்பை அளவிட முடியவில்லை."},
    # ---------------------------------------------------------------- explanations: shared
    "exp.insufficient": {
        "en": "Not enough measurements to judge: {detail}.",
        "si": "විනිශ්චය කිරීමට ප්‍රමාණවත් මිනුම් නැත: {detail}.",
        "ta": "தீர்மானிக்க போதுமான அளவீடுகள் இல்லை: {detail}."},
    "exp.insufficient.detail": {
        "en": "{metric} {phase}: {got} samples, at least {need} needed",
        "si": "{metric} {phase}: සාම්පල {got}, අවම වශයෙන් {need} ක් අවශ්‍යයි",
        "ta": "{metric} {phase}: {got} மாதிரிகள், குறைந்தது {need} தேவை"},
    "exp.noisy": {
        "en": "{metric} varied too much while measuring (by up to about {noise} {unit}) to tell whether the fix "
              "helped.",
        "si": "විසඳුම උපකාරී වූයේද යන්න කිව නොහැකි තරම් මනින අතරතුර {metric} වෙනස් විය ({unit} {noise} පමණ දක්වා).",
        "ta": "தீர்வு உதவியதா என்று சொல்ல முடியாத அளவுக்கு அளவிடும்போது {metric} மாறியது (சுமார் {noise} {unit} வரை)."},

    # ---------------------------------------------------------------- notes
    "note.target_exited": {"en": "{name} has exited.", "si": "{name} වැසී ඇත.", "ta": "{name} மூடப்பட்டது."},
    "note.target_running": {"en": "{name} is still running.", "si": "{name} තවමත් ක්‍රියාත්මකයි.",
                            "ta": "{name} இன்னும் இயங்குகிறது."},
    "note.target_busy": {"en": "{name} is still running and using about {cpu}% of the CPU.",
                         "si": "{name} තවමත් ක්‍රියාත්මක වන අතර CPU වලින් {cpu}% පමණ භාවිත කරයි.",
                         "ta": "{name} இன்னும் இயங்கி CPU இல் சுமார் {cpu}% பயன்படுத்துகிறது."},
    "note.other_cause": {"en": "The drop happened while {name} was still running, so it may have another cause.",
                         "si": "{name} තවමත් ක්‍රියාත්මක වෙද්දී අඩුවීම සිදු විය, එබැවින් එයට වෙනත් හේතුවක් තිබිය හැක.",
                         "ta": "{name} இன்னும் இயங்கும்போதே குறைவு நிகழ்ந்தது, எனவே அதற்கு வேறு காரணம் இருக்கலாம்."},
    "note.closed_no_effect": {
        "en": "{name} has exited, but overall use did not drop: something else is probably using the resources.",
        "si": "{name} වැසී ඇත, නමුත් සමස්ත භාවිතය අඩු නොවීය: වෙනත් දෙයක් සම්පත් භාවිත කරනවා විය හැක.",
        "ta": "{name} மூடப்பட்டது, ஆனால் மொத்த பயன்பாடு குறையவில்லை: வேறு ஏதோ வளங்களைப் பயன்படுத்துகிறது போலும்."},
    "note.estimate": {"en": "The dry run estimated {estimate} GB; {recovered} GB was measured.",
                      "si": "පෙරදසුන GB {estimate} ක් ඇස්තමේන්තු කළේය; මනින ලද්දේ GB {recovered} කි.",
                      "ta": "முன்னோட்டம் {estimate} GB என மதிப்பிட்டது; அளவிடப்பட்டது {recovered} GB."},
    "note.still_high_cpu": {"en": "CPU use is still high ({after}%).", "si": "CPU භාවිතය තවමත් ඉහළයි ({after}%).",
                            "ta": "CPU பயன்பாடு இன்னும் அதிகம் ({after}%)."},
    "note.still_high_memory": {"en": "Memory use is still high ({after}%).",
                               "si": "මතක භාවිතය තවමත් ඉහළයි ({after}%).",
                               "ta": "நினைவக பயன்பாடு இன்னும் அதிகம் ({after}%)."},
    "note.still_low_disk": {"en": "Free space is still low ({after} GB).", "si": "නිදහස් ඉඩ තවමත් අඩුයි (GB {after}).",
                            "ta": "காலி இடம் இன்னும் குறைவு ({after} GB)."},
    "note.executed_not_proof": {
        "en": "The fix ran successfully, but that alone doesn't show the problem is solved.",
        "si": "විසඳුම සාර්ථකව ක්‍රියාත්මක විය, නමුත් එයින් පමණක් ගැටලුව විසඳී ඇති බව නොපෙන්වයි.",
        "ta": "தீர்வு வெற்றிகரமாக இயங்கியது, ஆனால் அது மட்டும் பிரச்சினை தீர்ந்ததைக் காட்டாது."},
    "note.execution_incomplete": {
        "en": "The fix did not complete ({status}); the measurements are shown for reference.",
        "si": "විසඳුම සම්පූර්ණ නොවීය ({status}); මිනුම් යොමුව සඳහා පෙන්වා ඇත.",
        "ta": "தீர்வு முழுமையடையவில்லை ({status}); அளவீடுகள் குறிப்புக்காகக் காட்டப்படுகின்றன."},
    "note.attribution": {
        "en": "This compares measurements before and after the fix. Other activity on the laptop can change them too, "
              "so it doesn't prove what caused the problem.",
        "si": "මෙය විසඳුමට පෙර සහ පසු මිනුම් සංසන්දනය කරයි. ලැප්ටොප් එකේ වෙනත් ක්‍රියාකාරකම් ද ඒවා වෙනස් කළ හැකි "
              "බැවින්, ගැටලුවට හේතුව කුමක්දැයි මෙයින් ඔප්පු නොවේ.",
        "ta": "இது தீர்வுக்கு முன்னும் பின்னும் உள்ள அளவீடுகளை ஒப்பிடுகிறது. லேப்டாப்பில் உள்ள பிற செயல்பாடுகளும் அவற்றை "
              "மாற்றலாம், எனவே பிரச்சினைக்கான காரணத்தை இது நிரூபிக்காது."},
    "note.quality": {"en": "Sampling quality: before the fix {before}, after the fix {after}.",
                     "si": "සාම්පල ගුණත්වය: විසඳුමට පෙර {before}, විසඳුමෙන් පසු {after}.",
                     "ta": "மாதிரி தரம்: தீர்வுக்கு முன் {before}, தீர்வுக்குப் பின் {after}."},

    # ---------------------------------------------------------------- productivity
    "prod.title": {"en": "Time to a verified result", "si": "තහවුරු කළ ප්‍රතිඵලයකට ගත වූ කාලය",
                   "ta": "சரிபார்க்கப்பட்ட முடிவுக்கான நேரம்"},
    "prod.line": {
        "en": "{elapsed} from your first message to this verified result · {interactions} interactions · "
              "{approved} approved fix(es)",
        "si": "ඔබගේ පළමු පණිවිඩයේ සිට මෙම තහවුරු කළ ප්‍රතිඵලය දක්වා {elapsed} · අන්තර්ක්‍රියා {interactions} · "
              "අනුමත විසඳුම් {approved}",
        "ta": "உங்கள் முதல் செய்தியிலிருந்து இந்த சரிபார்க்கப்பட்ட முடிவு வரை {elapsed} · {interactions} தொடர்புகள் · "
              "{approved} அங்கீகரிக்கப்பட்ட தீர்வு(கள்)"},
    "prod.faster": {"en": "{diff} faster than your manual baseline ({baseline}).",
                    "si": "ඔබගේ අතින් මැනූ මූලික කාලයට ({baseline}) වඩා {diff} ඉක්මනින්.",
                    "ta": "உங்கள் கைமுறை அடிப்படை நேரத்தை ({baseline}) விட {diff} வேகமாக."},
    "prod.slower": {"en": "{diff} slower than your manual baseline ({baseline}).",
                    "si": "ඔබගේ අතින් මැනූ මූලික කාලයට ({baseline}) වඩා {diff} සෙමින්.",
                    "ta": "உங்கள் கைமுறை அடிப்படை நேரத்தை ({baseline}) விட {diff} மெதுவாக."},
    "prod.interactions_baseline": {"en": "Manual baseline: {count} interactions.",
                                   "si": "අතින් මැනූ මූලිකය: අන්තර්ක්‍රියා {count}.",
                                   "ta": "கைமுறை அடிப்படை: {count} தொடர்புகள்."},
    "prod.no_baseline": {"en": "No manual baseline is set, so there is nothing to compare with. Add one you "
                               "measured yourself in Settings.",
                         "si": "අතින් මැනූ මූලිකයක් සකසා නැති බැවින් සංසන්දනය කිරීමට කිසිවක් නැත. ඔබ විසින්ම මැනූ "
                               "එකක් සැකසුම් තුළ එක් කරන්න.",
                         "ta": "கைமுறை அடிப்படை அமைக்கப்படாததால் ஒப்பிட எதுவும் இல்லை. நீங்களே அளந்த ஒன்றை "
                               "அமைப்புகளில் சேர்க்கவும்."},
    "dur.seconds": {"en": "{s} s", "si": "තත්. {s}", "ta": "{s} வி"},
    "dur.minutes": {"en": "{m} min {s} s", "si": "මිනි. {m} තත්. {s}", "ta": "{m} நிமி {s} வி"},
}
