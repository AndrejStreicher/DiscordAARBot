"""All Czech texts shown to Discord users."""

# Commands
CMD_AAR = "Ohodnotit tuto misi"
CMD_SUMMARY = "Uzavřít hodnocení, zveřejnit report a uzamknout příspěvek"
CMD_REOPEN = "Znovu otevřít hodnocení mise a odemknout příspěvek"
CMD_HISTORY = "Zobrazit přehled hodnocení posledních misí"
CMD_SETUP = "Nastavit bota na tomto serveru (nevyplněné role se zruší)"
CMD_SETTINGS = "Zobrazit nastavení bota na tomto serveru"
CMD_RESET = "Smazat nastavení bota na tomto serveru"
OPTION_FORUM = "Fórum, kde každý příspěvek je jedna mise"
OPTION_MANAGER = "Role, která smí uzavírat hodnocení (správci serveru smí vždy)"
OPTION_PING = "Role, která se označí u nové mise"

# Server setup
NOT_SET_UP = (
    "Bot na tomto serveru ještě není nastavený. Požádejte správce serveru, "
    "aby spustil `/aar-setup`."
)
SETUP_SAVED = "Nastavení je uložené."
SETTINGS = "Fórum: <#{forum}>\nRole pro správu: {manager}\nRole k označení: {ping}"
ADMINS_ONLY = "žádná (jen správci serveru)"
NO_ROLE = "žádná"
SETTINGS_CLEARED = "Nastavení je smazané. Uložená hodnocení zůstala zachovaná."
EVERYONE_NOT_ALLOWED = "Roli @everyone použít nelze, vyberte jinou roli."
MISSING_PERMISSIONS = "Pozor, botovi ve fóru chybí oprávnění: {permissions}."
PING_NOT_MENTIONABLE = (
    "Pozor, roli k označení bot nemůže zmínit. Povolte zmiňování v nastavení role, "
    "nebo dejte botovi oprávnění zmiňovat všechny role."
)

# Prompt posted in every new mission thread
PROMPT = (
    "**Jaká byla mise?** Ohodnoťte ji, zabere to jen chvilku. Funguje i příkaz `/aar`.\n"
    "Vaše hodnocení se zveřejní v tomto vlákně pod vaším jménem. Dokud je hodnocení "
    "otevřené, můžete ho změnit.\n"
    "Komentáře napište sem do vlákna jako obyčejné zprávy. Můžete jich napsat kolik "
    "chcete a každý se započítá do rozboru mise."
)
PROMPT_RATING_COUNT = "Počet hodnocení: **{count}**"
RATE_BUTTON = "Ohodnotit misi"

# Form
FORM_TITLE = "Hodnocení mise"
RATING_PLACEHOLDER = "Vyberte 1–10 (10 = nejlepší)"
RATING_WORST = "1 – velmi špatné"
RATING_BEST = "10 – výborné"

# Replies visible only to the user
SAVED = "Díky, hodnocení je zveřejněné ve vlákně."
UPDATED = "Hodnocení je upravené."
SAVED_NOT_POSTED = (
    "Hodnocení je uložené, ale nepodařilo se ho zveřejnit ve vlákně. Zkuste ho odeslat znovu."
)
WRONG_PLACE = "Tento příkaz funguje jen v příspěvku ve fóru určeném pro hodnocení misí."
CLOSED = "Hodnocení této mise je už uzavřené."
NOT_ALLOWED = "Na tohle nemáte oprávnění."
NO_SUBMISSIONS = "Zatím nikdo neposlal hodnocení, report nevznikl a hodnocení zůstává otevřené."
ALREADY_SUMMARIZED = (
    "Report už byl zveřejněn. Pokud ho chcete vytvořit znovu, použijte nejdřív `/aar-reopen`."
)
SUMMARY_RUNNING = "Report se právě vytváří, počkejte prosím."
SUMMARY_DONE = "Report je zveřejněný a příspěvek uzavřený a uzamčený."
SUMMARY_NOT_LOCKED = (
    "Report je zveřejněný a hodnocení uzavřené, ale příspěvek se nepodařilo uzamknout. "
    "Dejte botovi oprávnění Manage Threads, nebo příspěvek uzamkněte ručně."
)
SUMMARY_POST_FAILED = (
    "Hodnocení je uzavřené, ale report se nepodařilo celý odeslat. "
    "Zkontrolujte oprávnění bota a spusťte `/aar-summary` znovu."
)
REOPENED = "Hodnocení je znovu otevřené a příspěvek odemčený. Uložené odpovědi zůstaly zachované."
REOPENED_STILL_LOCKED = (
    "Hodnocení je znovu otevřené, ale příspěvek se nepodařilo odemknout. "
    "Dejte botovi oprávnění Manage Threads, nebo příspěvek odemkněte ručně."
)
NOT_CLOSED = "Hodnocení této mise není uzavřené."
UNEXPECTED_ERROR = "Něco se pokazilo. Zkuste to prosím znovu."

# Report
REPORT_TITLE = "VYHODNOCENÍ MISE — {title}"
PARTICIPATION = "Účast"
PARTICIPANT_COUNT = "Počet hodnocení: {count}\nPočet komentářů: {comments}"
AVERAGES = "Průměrná hodnocení"
OVERALL_SCORE = "Celkové skóre"
OVERALL_NOTE = "Průměr kategorií: {categories}."
HIGHEST = "Nejlépe hodnoceno"
LOWEST = "Nejhůře hodnoceno"
ALL_EQUAL = "Všechny kategorie stejně"

ANALYSIS_TITLE = "Rozbor komentářů (AI)"
POSITIVES = "Co se povedlo"
IMPROVEMENTS = "Co zlepšit"
THEMES = "Opakující se témata"
RECOMMENDATIONS = "Doporučení"
ASSESSMENT = "Celkové zhodnocení"
NO_ITEMS = "Nic konkrétního."
NO_THEMES = "Z komentářů nelze spolehlivě určit opakující se témata."
AI_DISCLAIMER = "Vytvořeno pomocí AI, může obsahovat chyby."
AI_FAILED = (
    "Rozbor komentářů se nepodařilo vytvořit. Číselné výsledky a komentáře tím nejsou dotčené."
)
NO_COMMENTS = "Nikdo neposlal písemný komentář."
COMMENTS_UNREADABLE = (
    "Komentáře z vlákna se nepodařilo přečíst, proto nejsou v rozboru. "
    "Zkontrolujte botovi oprávnění Read Message History."
)

COMMENTS_TITLE = "Další komentáře hráčů"
CONTINUED = "(pokračování)"

# History
HISTORY_TITLE = "Historie hodnocení misí"
NO_HISTORY = "Zatím nebyla hodnocena žádná mise."
HISTORY_OPEN = "otevřeno"
