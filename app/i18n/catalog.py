"""Translations. Keys are stable identifiers; placeholders in {braces} carry facts."""

from __future__ import annotations

MESSAGES: dict[str, dict[str, str]] = {
    # ---------------------------------------------------------------- evidence: memory
    "ev.memory_usage": {
        "en": "Memory use is {pct}% ({used} of {total} GB used, {avail} GB available).",
        "si": "මතක භාවිතය {pct}% කි ({total} GB න් {used} GB භාවිතයේ, {avail} GB ලබා ගත හැක).",
        "ta": "நினைவக பயன்பாடு {pct}% ({total} GB இல் {used} GB பயன்பாட்டில், {avail} GB கிடைக்கிறது).",
    },
    "ev.memory_top_process": {
        "en": "{name} is using {mb} MB of memory ({share}% of the total).",
        "si": "{name} මතකයෙන් MB {mb} ක් භාවිත කරයි (මුළු ප්‍රමාණයෙන් {share}%).",
        "ta": "{name} {mb} MB நினைவகத்தைப் பயன்படுத்துகிறது (மொத்தத்தில் {share}%).",
    },
    "ev.memory_growth": {
        "en": "{name} grew from {start} MB to {current} MB in {minutes} min (about {rate} MB/min).",
        "si": "{name} මිනිත්තු {minutes} ක් තුළ MB {start} සිට MB {current} දක්වා වැඩි විය (මිනිත්තුවකට MB {rate} පමණ).",
        "ta": "{name} {minutes} நிமிடங்களில் {start} MB இலிருந்து {current} MB ஆக உயர்ந்தது (நிமிடத்திற்கு சுமார் {rate} MB).",
    },
    "ev.memory_pressure_assumption": {
        "en": "When memory is nearly full, Windows moves data to the disk, which can make apps feel slow.",
        "si": "මතකය බොහෝ දුරට පිරී ඇති විට Windows දත්ත තැටියට ගෙන යයි; එයින් යෙදුම් මන්දගාමී විය හැක.",
        "ta": "நினைவகம் கிட்டத்தட்ட நிரம்பும்போது Windows தரவை வட்டுக்கு நகர்த்துகிறது; இதனால் பயன்பாடுகள் மெதுவாகலாம்.",
    },
    # ---------------------------------------------------------------- evidence: CPU
    "ev.cpu_usage": {
        "en": "CPU averaged {avg}% over {seconds} s (peak {max}%), and was above 80% in {high}% of samples.",
        "si": "තත්පර {seconds} ක් තුළ CPU සාමාන්‍යය {avg}% විය (උපරිමය {max}%); නියැදි වලින් {high}% ක 80% ට වඩා ඉහළ විය.",
        "ta": "{seconds} விநாடிகளில் CPU சராசரி {avg}% (உச்சம் {max}%); {high}% மாதிரிகளில் 80% க்கு மேல் இருந்தது.",
    },
    "ev.cpu_top_process": {
        "en": "{name} is using {pct}% of total CPU.",
        "si": "{name} මුළු CPU වලින් {pct}% ක් භාවිත කරයි.",
        "ta": "{name} மொத்த CPU இல் {pct}% பயன்படுத்துகிறது.",
    },
    "ev.cpu_load_assumption": {
        "en": "A processor that stays this busy leaves little room for other apps, so they can respond slowly.",
        "si": "මෙතරම් කාර්යබහුල CPU එකක් අනෙක් යෙදුම් සඳහා ඉඩ අඩු කරයි; එබැවින් ඒවා ප්‍රමාද විය හැක.",
        "ta": "இவ்வளவு பரபரப்பான CPU மற்ற பயன்பாடுகளுக்கு குறைந்த இடமே விடுகிறது; அதனால் அவை மெதுவாக பதிலளிக்கலாம்.",
    },
    # ---------------------------------------------------------------- evidence: disk
    "ev.disk_free": {
        "en": "Drive {mount} has {free} GB free of {total} GB ({pct}% used).",
        "si": "{mount} ධාවකයේ GB {total} න් GB {free} ක් නිදහස්ය ({pct}% භාවිතයේ).",
        "ta": "{mount} இயக்ககத்தில் {total} GB இல் {free} GB காலியாக உள்ளது ({pct}% பயன்பாட்டில்).",
    },
    "ev.temp_reclaimable": {
        "en": "About {gb} GB of temporary files older than {days} day(s) could be removed from your temp folder.",
        "si": "ඔබගේ තාවකාලික ෆෝල්ඩරයෙන් දින {days} කට වඩා පැරණි තාවකාලික ගොනු GB {gb} ක් පමණ ඉවත් කළ හැක.",
        "ta": "உங்கள் தற்காலிக கோப்புறையிலிருந்து {days} நாளுக்கு மேல் பழைய சுமார் {gb} GB தற்காலிக கோப்புகளை நீக்கலாம்.",
    },
    "ev.temp_small": {
        "en": "Old temporary files total only {gb} GB, so cleaning them would not free much space.",
        "si": "පැරණි තාවකාලික ගොනු GB {gb} ක් පමණි; ඒවා ඉවත් කිරීමෙන් වැඩි ඉඩක් නොලැබේ.",
        "ta": "பழைய தற்காலிக கோப்புகள் மொத்தம் {gb} GB மட்டுமே; அவற்றை நீக்குவதால் அதிக இடம் கிடைக்காது.",
    },
    "ev.disk_assumption": {
        "en": "Windows needs free space for updates and virtual memory; very low space can slow it down.",
        "si": "යාවත්කාලීන කිරීම් සහ අතථ්‍ය මතකය සඳහා Windows හට නිදහස් ඉඩ අවශ්‍යයි; ඉඩ ඉතා අඩු නම් එය මන්දගාමී විය හැක.",
        "ta": "புதுப்பிப்புகளுக்கும் மெய்நிகர் நினைவகத்துக்கும் Windows க்கு காலி இடம் தேவை; இடம் மிகக் குறைவானால் அது மெதுவாகலாம்.",
    },
    # ---------------------------------------------------------------- evidence: network
    "ev.net_no_network": {
        "en": "No network adapter is connected (Wi-Fi off or cable unplugged).",
        "si": "කිසිදු ජාල ඇඩැප්ටරයක් සම්බන්ධ වී නැත (Wi-Fi අක්‍රියයි හෝ කේබලය ගලවා ඇත).",
        "ta": "எந்த பிணைய அடாப்டரும் இணைக்கப்படவில்லை (Wi-Fi அணைக்கப்பட்டுள்ளது அல்லது கேபிள் துண்டிக்கப்பட்டுள்ளது).",
    },
    "ev.net_no_internet": {
        "en": "A network adapter is connected, but no internet host answered (including reference addresses).",
        "si": "ජාල ඇඩැප්ටරයක් සම්බන්ධ වී ඇත, නමුත් කිසිදු අන්තර්ජාල සත්කාරකයක් ප්‍රතිචාර නොදැක්වීය.",
        "ta": "பிணைய அடாப்டர் இணைக்கப்பட்டுள்ளது, ஆனால் எந்த இணைய ஹோஸ்டும் பதிலளிக்கவில்லை.",
    },
    "ev.net_dns": {
        "en": "The internet is reachable, but the name {host} could not be resolved (DNS).",
        "si": "අන්තර්ජාලයට ළඟා විය හැක, නමුත් {host} නාමය විසඳිය නොහැකි විය (DNS).",
        "ta": "இணையத்தை அடைய முடிகிறது, ஆனால் {host} என்ற பெயரைத் தீர்க்க முடியவில்லை (DNS).",
    },
    "ev.net_degraded": {
        "en": "The connection is slow or unreliable: median {latency} ms, {loss}% of connection attempts failed.",
        "si": "සම්බන්ධතාවය මන්දගාමී හෝ අස්ථායීයි: මධ්‍යන්‍ය ms {latency}, සම්බන්ධතා උත්සාහයන්ගෙන් {loss}% අසාර්ථකයි.",
        "ta": "இணைப்பு மெதுவாக அல்லது நிலையற்றதாக உள்ளது: இடைநிலை {latency} ms, {loss}% இணைப்பு முயற்சிகள் தோல்வியடைந்தன.",
    },
    "ev.net_online": {
        "en": "The connection is working: median {latency} ms, {loss}% of connection attempts failed.",
        "si": "සම්බන්ධතාවය ක්‍රියා කරයි: මධ්‍යන්‍ය ms {latency}, සම්බන්ධතා උත්සාහයන්ගෙන් {loss}% අසාර්ථකයි.",
        "ta": "இணைப்பு செயல்படுகிறது: இடைநிலை {latency} ms, {loss}% இணைப்பு முயற்சிகள் தோல்வியடைந்தன.",
    },
    "ev.net_iface_errors": {
        "en": "Adapter {name} reported {errors} errors and {drops} dropped packets.",
        "si": "{name} ඇඩැප්ටරය දෝෂ {errors} ක් සහ අතහැරුණු පැකට් {drops} ක් වාර්තා කළේය.",
        "ta": "{name} அடாப்டர் {errors} பிழைகளையும் {drops} கைவிடப்பட்ட பாக்கெட்டுகளையும் பதிவு செய்தது.",
    },
    "ev.local_load_assumption": {
        "en": "High CPU or memory use on this laptop can also make calls and video stutter.",
        "si": "මෙම ලැප්ටොප් එකේ ඉහළ CPU හෝ මතක භාවිතය ද ඇමතුම් සහ වීඩියෝ ඇනහිටීමට හේතු විය හැක.",
        "ta": "இந்த லேப்டாப்பில் அதிக CPU அல்லது நினைவக பயன்பாடும் அழைப்புகளையும் வீடியோவையும் தடுமாறச் செய்யலாம்.",
    },
    "ev.all_normal": {
        "en": "CPU {cpu}%, memory {mem}%, drive {mount} {disk}% used, network: {net}.",
        "si": "CPU {cpu}%, මතකය {mem}%, {mount} ධාවකය {disk}% භාවිතයේ, ජාලය: {net}.",
        "ta": "CPU {cpu}%, நினைவகம் {mem}%, {mount} இயக்ககம் {disk}% பயன்பாட்டில், பிணையம்: {net}.",
    },
    # ---------------------------------------------------------------- contributing factors
    "factor.memory_growth": {
        "en": "{name} using steadily more memory",
        "si": "{name} ක්‍රමයෙන් වැඩි මතකයක් භාවිත කිරීම",
        "ta": "{name} படிப்படியாக அதிக நினைவகத்தைப் பயன்படுத்துவது",
    },
    "factor.memory_process": {
        "en": "{name} using a large share of memory",
        "si": "{name} මතකයෙන් විශාල කොටසක් භාවිත කිරීම",
        "ta": "{name} நினைவகத்தின் பெரும் பகுதியைப் பயன்படுத்துவது",
    },
    "factor.memory_general": {
        "en": "Many applications together using most of the memory",
        "si": "බොහෝ යෙදුම් එක්ව මතකයෙන් වැඩි කොටසක් භාවිත කිරීම",
        "ta": "பல பயன்பாடுகள் சேர்ந்து நினைவகத்தின் பெரும்பகுதியைப் பயன்படுத்துவது",
    },
    "factor.cpu_process": {
        "en": "{name} keeping the processor busy",
        "si": "{name} CPU එක කාර්යබහුලව තබා ගැනීම",
        "ta": "{name} செயலியை பரபரப்பாக வைத்திருப்பது",
    },
    "factor.cpu_general": {
        "en": "Sustained high CPU use across several programs",
        "si": "වැඩසටහන් කිහිපයක් පුරා දිගටම ඉහළ CPU භාවිතය",
        "ta": "பல நிரல்களில் தொடர்ச்சியான அதிக CPU பயன்பாடு",
    },
    "factor.disk_low": {
        "en": "Very little free space on drive {mount}",
        "si": "{mount} ධාවකයේ නිදහස් ඉඩ ඉතා අඩු වීම",
        "ta": "{mount} இயக்ககத்தில் மிகக் குறைந்த காலி இடம்",
    },
    "factor.net_no_network": {
        "en": "No network connection on this laptop",
        "si": "මෙම ලැප්ටොප් එකේ ජාල සම්බන්ධතාවයක් නොමැති වීම",
        "ta": "இந்த லேப்டாப்பில் பிணைய இணைப்பு இல்லாதது",
    },
    "factor.net_no_internet": {
        "en": "The network is connected but the internet is not reachable",
        "si": "ජාලය සම්බන්ධ වුවද අන්තර්ජාලයට ළඟා විය නොහැකි වීම",
        "ta": "பிணையம் இணைக்கப்பட்டிருந்தும் இணையத்தை அடைய முடியாதது",
    },
    "factor.net_dns": {
        "en": "Website names are not resolving (DNS)",
        "si": "වෙබ් අඩවි නාම විසඳීම අසාර්ථක වීම (DNS)",
        "ta": "இணையதள பெயர்கள் தீர்க்கப்படாதது (DNS)",
    },
    "factor.net_degraded": {
        "en": "A slow or unstable network connection",
        "si": "මන්දගාමී හෝ අස්ථායී ජාල සම්බන්ධතාවයක්",
        "ta": "மெதுவான அல்லது நிலையற்ற பிணைய இணைப்பு",
    },
    "factor.none": {
        "en": "No clear contributing factor in the current measurements",
        "si": "වත්මන් මිනුම් වල පැහැදිලි දායක සාධකයක් නැත",
        "ta": "தற்போதைய அளவீடுகளில் தெளிவான காரணி இல்லை",
    },
    "factor.insufficient": {
        "en": "Not enough measurements yet",
        "si": "තවමත් ප්‍රමාණවත් මිනුම් නැත",
        "ta": "இன்னும் போதுமான அளவீடுகள் இல்லை",
    },
    # ---------------------------------------------------------------- ruled out
    "ro.memory_ok": {
        "en": "Memory use was normal ({pct}%, {avail} GB available).",
        "si": "මතක භාවිතය සාමාන්‍ය විය ({pct}%, GB {avail} ලබා ගත හැක).",
        "ta": "நினைவக பயன்பாடு இயல்பாக இருந்தது ({pct}%, {avail} GB கிடைக்கிறது).",
    },
    "ro.cpu_ok": {
        "en": "CPU use was normal (average {avg}%).",
        "si": "CPU භාවිතය සාමාන්‍ය විය (සාමාන්‍යය {avg}%).",
        "ta": "CPU பயன்பாடு இயல்பாக இருந்தது (சராசரி {avg}%).",
    },
    "ro.cpu_spike": {
        "en": "Only brief CPU spikes (peak {max}%, average {avg}%), not sustained load.",
        "si": "කෙටි CPU ඉහළ යාම් පමණි (උපරිමය {max}%, සාමාන්‍යය {avg}%), දිගු බරක් නොවේ.",
        "ta": "குறுகிய CPU உயர்வுகள் மட்டுமே (உச்சம் {max}%, சராசரி {avg}%), தொடர்ச்சியான சுமை அல்ல.",
    },
    "ro.disk_ok": {
        "en": "Drive {mount} has enough free space ({free} GB).",
        "si": "{mount} ධාවකයේ ප්‍රමාණවත් නිදහස් ඉඩ ඇත (GB {free}).",
        "ta": "{mount} இயக்ககத்தில் போதுமான காலி இடம் உள்ளது ({free} GB).",
    },
    "ro.net_ok": {
        "en": "The internet connection looked healthy ({latency} ms, {loss}% failed attempts).",
        "si": "අන්තර්ජාල සම්බන්ධතාවය හොඳ තත්ත්වයේ විය (ms {latency}, අසාර්ථක උත්සාහ {loss}%).",
        "ta": "இணைய இணைப்பு நன்றாக இருந்தது ({latency} ms, {loss}% தோல்வியுற்ற முயற்சிகள்).",
    },
    "ro.net_endpoint": {
        "en": "The internet was reachable; only the test endpoint did not answer.",
        "si": "අන්තර්ජාලයට ළඟා විය හැකි විය; පරීක්ෂණ ලිපිනය පමණක් ප්‍රතිචාර නොදැක්වීය.",
        "ta": "இணையத்தை அடைய முடிந்தது; சோதனை முனையம் மட்டுமே பதிலளிக்கவில்லை.",
    },
    "ro.local_ok_for_network": {
        "en": "CPU and memory on this laptop were normal, so the problem is more likely network-related.",
        "si": "මෙම ලැප්ටොප් එකේ CPU සහ මතකය සාමාන්‍ය විය; එබැවින් ගැටලුව ජාලයට සම්බන්ධ වීමට වැඩි ඉඩක් ඇත.",
        "ta": "இந்த லேப்டாப்பின் CPU மற்றும் நினைவகம் இயல்பாக இருந்தன; எனவே சிக்கல் பிணையம் தொடர்பானதாக இருக்க வாய்ப்பு அதிகம்.",
    },
    "ro.network_ok_for_local": {
        "en": "The network looked healthy, so load on this laptop is the more likely factor.",
        "si": "ජාලය හොඳ තත්ත්වයේ විය; එබැවින් මෙම ලැප්ටොප් එකේ බර වඩාත් විය හැකි සාධකයයි.",
        "ta": "பிணையம் நன்றாக இருந்தது; எனவே இந்த லேப்டாப்பின் சுமையே அதிக வாய்ப்புள்ள காரணி.",
    },
    # ---------------------------------------------------------------- limitations
    "lim.short_sampling": {
        "en": "Only {seconds} s of measurements were available; longer patterns may be missed.",
        "si": "මිනුම් තත්පර {seconds} ක් පමණක් තිබුණි; දිගු රටා මග හැරිය හැක.",
        "ta": "{seconds} விநாடி அளவீடுகள் மட்டுமே கிடைத்தன; நீண்ட முறைகள் தவறவிடப்படலாம்.",
    },
    "lim.restricted": {
        "en": "{count} protected system processes could not be fully read.",
        "si": "ආරක්ෂිත පද්ධති ක්‍රියාවලි {count} ක් සම්පූර්ණයෙන් කියවිය නොහැකි විය.",
        "ta": "{count} பாதுகாக்கப்பட்ட கணினி செயல்முறைகளை முழுமையாகப் படிக்க முடியவில்லை.",
    },
    "lim.collection_errors": {
        "en": "Some measurements failed: {sources}.",
        "si": "සමහර මිනුම් අසාර්ථක විය: {sources}.",
        "ta": "சில அளவீடுகள் தோல்வியடைந்தன: {sources}.",
    },
    "lim.network_unchecked": {
        "en": "The network had not been checked yet.",
        "si": "ජාලය තවම පරීක්ෂා කර නොතිබුණි.",
        "ta": "பிணையம் இன்னும் சரிபார்க்கப்படவில்லை.",
    },
    "lim.network_disabled": {
        "en": "Network checks are turned off, so the network could not be assessed.",
        "si": "ජාල පරීක්ෂා අක්‍රිය කර ඇති බැවින් ජාලය ඇගයීමට නොහැකි විය.",
        "ta": "பிணைய சோதனைகள் அணைக்கப்பட்டுள்ளதால் பிணையத்தை மதிப்பிட முடியவில்லை.",
    },
    "lim.intermittent": {
        "en": "If the problem comes and goes, run the diagnosis again while it is happening.",
        "si": "ගැටලුව වරින් වර ඇති වන්නේ නම්, එය සිදුවන අතරතුර නැවත පරීක්ෂා කරන්න.",
        "ta": "சிக்கல் வந்து போனால், அது நிகழும்போது மீண்டும் சோதிக்கவும்.",
    },
    "lim.simulated": {
        "en": "These are simulated demo values, not measurements of this laptop.",
        "si": "මේවා අනුකරණය කළ ආදර්ශන අගයන් මිස මෙම ලැප්ටොප් එකේ මිනුම් නොවේ.",
        "ta": "இவை உருவகப்படுத்தப்பட்ட டெமோ மதிப்புகள், இந்த லேப்டாப்பின் அளவீடுகள் அல்ல.",
    },
    "lim.temp_only": {
        "en": "Only the total size of old files in your temp folder was measured; personal folders were not inspected.",
        "si": "ඔබගේ තාවකාලික ෆෝල්ඩරයේ පැරණි ගොනු වල මුළු ප්‍රමාණය පමණක් මනින ලදී; පුද්ගලික ෆෝල්ඩර පරීක්ෂා නොකළේය.",
        "ta": "உங்கள் தற்காலிக கோப்புறையில் உள்ள பழைய கோப்புகளின் மொத்த அளவு மட்டுமே அளவிடப்பட்டது; தனிப்பட்ட கோப்புறைகள் ஆய்வு செய்யப்படவில்லை.",
    },
    "lim.both_network_and_local": {
        "en": "Both the network and the load on this laptop showed problems; either may contribute.",
        "si": "ජාලය සහ මෙම ලැප්ටොප් එකේ බර යන දෙකෙහිම ගැටලු පෙන්නුම් කළේය; දෙකම දායක විය හැක.",
        "ta": "பிணையம், இந்த லேப்டாப்பின் சுமை இரண்டிலும் சிக்கல்கள் தெரிந்தன; எதுவும் காரணமாக இருக்கலாம்.",
    },
    "lim.intent_mismatch": {
        "en": "You mentioned {topic}, but those measurements looked normal right now.",
        "si": "ඔබ {topic} ගැන සඳහන් කළා, නමුත් එම මිනුම් දැනට සාමාන්‍ය ලෙස පෙනුණි.",
        "ta": "நீங்கள் {topic} பற்றி குறிப்பிட்டீர்கள், ஆனால் அந்த அளவீடுகள் தற்போது இயல்பாக இருந்தன.",
    },
    "lim.no_monitoring": {
        "en": "Live monitoring is not running, so no measurements are available.",
        "si": "සජීවී නිරීක්ෂණය ක්‍රියාත්මක නොවන බැවින් මිනුම් නොමැත.",
        "ta": "நேரடி கண்காணிப்பு இயங்கவில்லை, எனவே அளவீடுகள் இல்லை.",
    },
    "lim.ai_unavailable": {
        "en": "AI analysis was not available ({reason}); this diagnosis uses Unstuck's built-in rules.",
        "si": "AI විශ්ලේෂණය ලබා ගත නොහැකි විය ({reason}); මෙම රෝග විනිශ්චය Unstuck හි ගොඩනඟන ලද නීති භාවිත කරයි.",
        "ta": "AI பகுப்பாய்வு கிடைக்கவில்லை ({reason}); இந்த கண்டறிதல் Unstuck இன் உள்ளமைந்த விதிகளைப் பயன்படுத்துகிறது.",
    },
    # ---------------------------------------------------------------- topics & severity words
    "topic.high_memory": {"en": "high memory use", "si": "ඉහළ මතක භාවිතය", "ta": "அதிக நினைவக பயன்பாடு"},
    "topic.high_cpu": {"en": "high CPU use", "si": "ඉහළ CPU භාවිතය", "ta": "அதிக CPU பயன்பாடு"},
    "topic.low_disk": {"en": "low disk space", "si": "අඩු තැටි ඉඩ", "ta": "குறைந்த வட்டு இடம்"},
    "topic.network": {"en": "network problems", "si": "ජාල ගැටලු", "ta": "பிணைய சிக்கல்கள்"},
    "sev.low": {"en": "mild", "si": "සුළු", "ta": "லேசான"},
    "sev.medium": {"en": "clear", "si": "පැහැදිලි", "ta": "தெளிவான"},
    "sev.high": {"en": "strong", "si": "ප්‍රබල", "ta": "வலுவான"},
    # ---------------------------------------------------------------- explanations
    "explain.problem": {
        "en": "Unstuck found {sev} signs of {topic}. The likely contributing factor is: {factor}. "
              "This is based on measurements from this laptop, but it is not a confirmed cause.",
        "si": "Unstuck විසින් {topic} පිළිබඳ {sev} සලකුණු සොයා ගන්නා ලදී. විය හැකි දායක සාධකය: {factor}. "
              "මෙය මෙම ලැප්ටොප් එකේ මිනුම් මත පදනම් වේ, නමුත් තහවුරු කළ හේතුවක් නොවේ.",
        "ta": "Unstuck {topic} குறித்த {sev} அறிகுறிகளைக் கண்டறிந்தது. சாத்தியமான காரணி: {factor}. "
              "இது இந்த லேப்டாப்பின் அளவீடுகளை அடிப்படையாகக் கொண்டது, ஆனால் உறுதிப்படுத்தப்பட்ட காரணம் அல்ல.",
    },
    "explain.no_issue": {
        "en": "Unstuck checked CPU, memory, disk and network and found nothing outside normal ranges right now.",
        "si": "Unstuck විසින් CPU, මතකය, තැටිය සහ ජාලය පරීක්ෂා කළ අතර දැනට සාමාන්‍ය පරාසයෙන් පිටත කිසිවක් හමු නොවීය.",
        "ta": "Unstuck CPU, நினைவகம், வட்டு, பிணையம் ஆகியவற்றைச் சோதித்தது; தற்போது இயல்பு வரம்புக்கு வெளியே எதுவும் இல்லை.",
    },
    "explain.insufficient": {
        "en": "Unstuck can't diagnose this yet because no measurements are available.",
        "si": "මිනුම් නොමැති බැවින් Unstuck හට තවම මෙය විනිශ්චය කළ නොහැක.",
        "ta": "அளவீடுகள் இல்லாததால் Unstuck இதை இன்னும் கண்டறிய முடியாது.",
    },
    "explain.suggest_action": {
        "en": "Suggested safe step: {action}. Nothing runs without your approval.",
        "si": "යෝජිත ආරක්ෂිත පියවර: {action}. ඔබගේ අනුමැතියකින් තොරව කිසිවක් ක්‍රියාත්මක නොවේ.",
        "ta": "பரிந்துரைக்கப்படும் பாதுகாப்பான படி: {action}. உங்கள் அனுமதியின்றி எதுவும் இயங்காது.",
    },
    "explain.suggest_ticket": {
        "en": "There is no safe automatic fix for this; Unstuck can prepare an IT ticket with this evidence.",
        "si": "මේ සඳහා ආරක්ෂිත ස්වයංක්‍රීය විසඳුමක් නැත; Unstuck හට මෙම සාක්ෂි සමඟ IT ටිකට්පතක් සකස් කළ හැක.",
        "ta": "இதற்கு பாதுகாப்பான தானியங்கி தீர்வு இல்லை; இந்த ஆதாரங்களுடன் Unstuck IT டிக்கெட்டைத் தயாரிக்கலாம்.",
    },
    # ---------------------------------------------------------------- actions
    "action.close_app.title": {"en": "Close {name}", "si": "{name} වසන්න", "ta": "{name} ஐ மூடு"},
    "action.close_app.summary": {
        "en": "Ask {name} to close so its memory and CPU are released. Save your work in it first.",
        "si": "{name} හි මතකය සහ CPU නිදහස් කිරීමට එය වසන්න. පළමුව එහි ඔබගේ වැඩ සුරකින්න.",
        "ta": "{name} இன் நினைவகமும் CPU உம் விடுவிக்கப்பட அதை மூடச் சொல்லும். முதலில் அதில் உள்ள உங்கள் வேலையைச் சேமிக்கவும்.",
    },
    "action.close_app.do1": {
        "en": "Send {name} a normal close request (like clicking X)",
        "si": "{name} වෙත සාමාන්‍ය වසා දැමීමේ ඉල්ලීමක් යවන්න (X ක්ලික් කිරීම වැනි)",
        "ta": "{name} க்கு சாதாரண மூடும் கோரிக்கையை அனுப்பும் (X ஐ கிளிக் செய்வது போல)",
    },
    "action.close_app.do2": {
        "en": "Measure memory and CPU again afterwards",
        "si": "පසුව මතකය සහ CPU නැවත මනින්න",
        "ta": "பிறகு நினைவகத்தையும் CPU வையும் மீண்டும் அளவிடும்",
    },
    "action.close_app.dont1": {
        "en": "Close any other app or system process",
        "si": "වෙනත් යෙදුමක් හෝ පද්ධති ක්‍රියාවලියක් වසා දැමීම",
        "ta": "வேறு எந்த பயன்பாட்டையும் கணினி செயல்முறையையும் மூடுவது",
    },
    "action.close_app.dont2": {
        "en": "Delete any files or settings",
        "si": "කිසිදු ගොනුවක් හෝ සැකසුමක් මකා දැමීම",
        "ta": "எந்த கோப்பையும் அமைப்பையும் நீக்குவது",
    },
    "action.clean_temp_files.title": {
        "en": "Clean old temporary files", "si": "පැරණි තාවකාලික ගොනු පිරිසිදු කරන්න",
        "ta": "பழைய தற்காலிக கோப்புகளை சுத்தம் செய்",
    },
    "action.clean_temp_files.summary": {
        "en": "Delete temporary files older than {days} day(s) from your temp folder (about {gb} GB).",
        "si": "ඔබගේ තාවකාලික ෆෝල්ඩරයෙන් දින {days} කට වඩා පැරණි තාවකාලික ගොනු මකන්න (GB {gb} පමණ).",
        "ta": "உங்கள் தற்காலிக கோப்புறையிலிருந்து {days} நாளுக்கு மேல் பழைய தற்காலிக கோப்புகளை நீக்கும் (சுமார் {gb} GB).",
    },
    "action.clean_temp_files.do1": {
        "en": "Delete files older than {days} day(s) in your user temp folder",
        "si": "ඔබගේ පරිශීලක තාවකාලික ෆෝල්ඩරයේ දින {days} කට වඩා පැරණි ගොනු මකන්න",
        "ta": "உங்கள் பயனர் தற்காலிக கோப்புறையில் {days} நாளுக்கு மேல் பழைய கோப்புகளை நீக்கும்",
    },
    "action.clean_temp_files.do2": {
        "en": "Skip any file that is in use", "si": "භාවිතයේ ඇති ඕනෑම ගොනුවක් මඟ හරින්න",
        "ta": "பயன்பாட்டில் உள்ள கோப்புகளைத் தவிர்க்கும்",
    },
    "action.clean_temp_files.dont1": {
        "en": "Touch Documents, Desktop, Downloads or any personal folder",
        "si": "Documents, Desktop, Downloads හෝ ඕනෑම පුද්ගලික ෆෝල්ඩරයක් ස්පර්ශ කිරීම",
        "ta": "Documents, Desktop, Downloads அல்லது எந்த தனிப்பட்ட கோப்புறையையும் தொடுவது",
    },
    "action.clean_temp_files.dont2": {
        "en": "Empty the Recycle Bin", "si": "ප්‍රතිචක්‍රීකරණ බඳුන හිස් කිරීම", "ta": "மறுசுழற்சி தொட்டியைக் காலி செய்வது",
    },
    "action.flush_dns.title": {"en": "Flush the DNS cache", "si": "DNS හැඹිලිය හිස් කරන්න", "ta": "DNS தற்காலிக சேமிப்பை அழி"},
    "action.flush_dns.summary": {
        "en": "Clear Windows' cached website-name lookups so they are looked up again.",
        "si": "Windows හි හැඹිලිගත වෙබ් අඩවි නාම සෙවීම් ඉවත් කර ඒවා නැවත සොයන්න.",
        "ta": "Windows சேமித்த இணையதள பெயர் தேடல்களை அழித்து அவற்றை மீண்டும் தேடச் செய்யும்.",
    },
    "action.flush_dns.do1": {
        "en": "Run the built-in Windows DNS cache flush", "si": "Windows හි ගොඩනඟන ලද DNS හැඹිලි හිස් කිරීම ධාවනය කරන්න",
        "ta": "Windows இன் உள்ளமைந்த DNS தற்காலிக சேமிப்பு அழிப்பை இயக்கும்",
    },
    "action.flush_dns.do2": {
        "en": "Check the connection again afterwards", "si": "පසුව සම්බන්ධතාවය නැවත පරීක්ෂා කරන්න",
        "ta": "பிறகு இணைப்பை மீண்டும் சரிபார்க்கும்",
    },
    "action.flush_dns.dont1": {
        "en": "Change network settings", "si": "ජාල සැකසුම් වෙනස් කිරීම", "ta": "பிணைய அமைப்புகளை மாற்றுவது",
    },
    "action.flush_dns.dont2": {
        "en": "Disconnect you from Wi-Fi", "si": "ඔබව Wi-Fi වෙතින් විසන්ධි කිරීම", "ta": "உங்களை Wi-Fi இலிருந்து துண்டிப்பது",
    },
    "action.create_it_ticket.title": {
        "en": "Prepare an IT ticket", "si": "IT ටිකට්පතක් සකසන්න", "ta": "IT டிக்கெட்டைத் தயார் செய்",
    },
    "action.create_it_ticket.summary": {
        "en": "Draft a ticket for IT with the evidence Unstuck collected. You review it before sending.",
        "si": "Unstuck එකතු කළ සාක්ෂි සමඟ IT සඳහා ටිකට්පතක් සකසන්න. යැවීමට පෙර ඔබ එය සමාලෝචනය කරයි.",
        "ta": "Unstuck சேகரித்த ஆதாரங்களுடன் IT க்கான டிக்கெட்டை வரைவு செய்யும். அனுப்பும் முன் நீங்கள் அதைச் சரிபார்க்கலாம்.",
    },
    "action.create_it_ticket.do1": {
        "en": "Summarise the problem and the measured evidence", "si": "ගැටලුව සහ මනින ලද සාක්ෂි සාරාංශ කරන්න",
        "ta": "சிக்கலையும் அளவிடப்பட்ட ஆதாரங்களையும் சுருக்கமாகக் கூறும்",
    },
    "action.create_it_ticket.do2": {
        "en": "Save it locally as a draft", "si": "එය කෙටුම්පතක් ලෙස දේශීයව සුරකින්න",
        "ta": "அதை வரைவாக உள்ளூரில் சேமிக்கும்",
    },
    "action.create_it_ticket.dont1": {
        "en": "Send anything without your review", "si": "ඔබගේ සමාලෝචනයකින් තොරව කිසිවක් යැවීම",
        "ta": "உங்கள் சரிபார்ப்பின்றி எதையும் அனுப்புவது",
    },
    "action.create_it_ticket.dont2": {
        "en": "Change anything on this laptop", "si": "මෙම ලැප්ටොප් එකේ කිසිවක් වෙනස් කිරීම",
        "ta": "இந்த லேப்டாப்பில் எதையும் மாற்றுவது",
    },
    # ---------------------------------------------------------------- category / severity labels
    "cat.high_memory": {"en": "High memory", "si": "ඉහළ මතක භාවිතය", "ta": "அதிக நினைவகம்"},
    "cat.high_cpu": {"en": "High CPU", "si": "ඉහළ CPU භාවිතය", "ta": "அதிக CPU"},
    "cat.low_disk": {"en": "Low disk space", "si": "අඩු තැටි ඉඩ", "ta": "குறைந்த வட்டு இடம்"},
    "cat.network": {"en": "Network", "si": "ජාලය", "ta": "பிணையம்"},
    "cat.no_issue_detected": {"en": "No issue detected", "si": "ගැටලුවක් හමු නොවීය", "ta": "சிக்கல் கண்டறியப்படவில்லை"},
    "cat.insufficient_data": {"en": "Not enough data", "si": "ප්‍රමාණවත් දත්ත නැත", "ta": "போதுமான தரவு இல்லை"},
    "sevlabel.low": {"en": "low", "si": "අඩු", "ta": "குறைவு"},
    "sevlabel.medium": {"en": "medium", "si": "මධ්‍යම", "ta": "நடுத்தரம்"},
    "sevlabel.high": {"en": "high", "si": "ඉහළ", "ta": "அதிகம்"},
    # ---------------------------------------------------------------- UI labels
    "ui.factor": {"en": "Likely contributing factor (not a confirmed cause)", "si": "විය හැකි දායක සාධකය (තහවුරු කළ හේතුවක් නොවේ)",
                  "ta": "சாத்தியமான காரணி (உறுதிப்படுத்தப்பட்ட காரணம் அல்ல)"},
    "ui.evidence": {"en": "Evidence", "si": "සාක්ෂි", "ta": "ஆதாரங்கள்"},
    "ui.ruled_out": {"en": "Ruled out", "si": "බැහැර කළ දේ", "ta": "நிராகரிக்கப்பட்டவை"},
    "ui.limitations": {"en": "Limitations", "si": "සීමාවන්", "ta": "வரம்புகள்"},
    "ui.confidence": {"en": "Confidence", "si": "විශ්වාසය", "ta": "நம்பிக்கை"},
    "ui.severity": {"en": "Severity", "si": "බරපතළකම", "ta": "தீவிரம்"},
    "ui.observed": {"en": "Observed", "si": "නිරීක්ෂිත", "ta": "கவனிக்கப்பட்டது"},
    "ui.assumption": {"en": "Assumption", "si": "උපකල්පනය", "ta": "அனுமானம்"},
}
