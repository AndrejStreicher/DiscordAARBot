"""All Czech texts shown to Discord users."""

# Commands
CMD_AAR = "Ohodnotit tuto misi"
CMD_COMMENT = "Napsat anonymní komentář k této misi"
CMD_SUMMARY = "Uzavřít hodnocení mise a zobrazit report (jen pro správce)"
CMD_REOPEN = "Znovu otevřít hodnocení mise"
CMD_HISTORY = "Zobrazit přehled hodnocení posledních misí"
CMD_SETUP = "Nastavit bota na tomto serveru (nevyplněné volby se zruší)"
CMD_SETTINGS = "Zobrazit nastavení bota na tomto serveru"
CMD_RESET = "Smazat nastavení bota na tomto serveru"
OPTION_FORUM = "Fórum, kde každý příspěvek je jedna mise"
OPTION_MANAGER = "Role, která smí uzavírat hodnocení (správci serveru smí vždy)"
OPTION_REPORT_CHANNEL = "Soukromý kanál nebo vlákno pro reporty (jinak jen soukromá odpověď)"

# Server setup
NOT_SET_UP = (
    "Bot na tomto serveru ještě není nastavený. Požádejte správce serveru, "
    "aby spustil `/aar-setup`."
)
SETUP_SAVED = "Nastavení je uložené."
SETTINGS = (
    "Fórum: <#{forum}>\nRole pro správu: {manager}\n"
    "Kanál pro reporty: {report_channel}"
)
ADMINS_ONLY = "žádná (jen správci serveru)"
REPORT_EPHEMERAL_ONLY = "žádný (jen soukromá odpověď správci)"
SETTINGS_CLEARED = "Nastavení je smazané. Uložená hodnocení zůstala zachovaná."
EVERYONE_NOT_ALLOWED = "Roli @everyone použít nelze, vyberte jinou roli."
MISSING_PERMISSIONS = "Pozor, botovi ve fóru chybí oprávnění: {permissions}."

# Prompt posted in every new mission thread
PROMPT = (
    "**Jaká byla mise?** Ohodnoťte ji, zabere to jen chvilku. Funguje i příkaz `/aar`.\n"
    "Vaše hodnocení i komentáře přes tlačítka se ve vlákně zveřejní **anonymně**. "
    "Dokud je hodnocení otevřené, můžete ho změnit.\n"
    "Písemnou zpětnou vazbu napište tlačítkem níže nebo příkazem `/aar-comment` — "
    "můžete poslat i více komentářů a všechny se započítají do rozboru mise."
)
PROMPT_RATING_COUNT = "Počet hodnocení: **{count}**"
RATE_BUTTON = "Ohodnotit misi"
COMMENT_BUTTON = "Napsat komentář"

# Forms
FORM_TITLE = "Hodnocení mise"
RATING_PLACEHOLDER = "Vyberte 1–10 (10 = nejlepší)"
RATING_WORST = "1 – velmi špatné"
RATING_BEST = "10 – výborné"
COMMENT_FORM_TITLE = "Anonymní komentář k misi"
COMMENT_FIELD_LABEL = "Komentář"
COMMENT_PLACEHOLDER = "Napište, co se povedlo, co zlepšit nebo co jste zažili..."

# Replies visible only to the user
SAVED = "Díky, hodnocení je anonymně zveřejněné ve vlákně."
UPDATED = "Hodnocení je upravené."
SAVED_NOT_POSTED = (
    "Hodnocení je uložené, ale nepodařilo se ho zveřejnit ve vlákně. Zkuste ho odeslat znovu."
)
COMMENT_SAVED = "Díky, komentář je anonymně zveřejněný ve vlákně."
COMMENT_SAVED_NOT_POSTED = (
    "Komentář je uložený do rozboru, ale nepodařilo se ho zveřejnit ve vlákně."
)
COMMENT_EMPTY = "Komentář nesmí být prázdný."
WRONG_PLACE = "Tento příkaz funguje jen v příspěvku ve fóru určeném pro hodnocení misí."
CLOSED = "Hodnocení této mise je už uzavřené."
NOT_ALLOWED = "Na tohle nemáte oprávnění."
NO_SUBMISSIONS = "Zatím nikdo neposlal hodnocení, report nevznikl a hodnocení zůstává otevřené."
ALREADY_SUMMARIZED = (
    "Report už byl zveřejněn. Pokud ho chcete vytvořit znovu, použijte nejdřív `/aar-reopen`."
)
SUMMARY_RUNNING = "Report se právě vytváří, počkejte prosím."
SUMMARY_DONE = "Hodnocení mise je uzavřené. Report vidíte jen vy."
SUMMARY_SENT_TO_CHANNEL = "Hodnocení mise je uzavřené a report byl odeslán do <#{channel}>."
SUMMARY_POST_FAILED = (
    "Hodnocení je uzavřené, ale report se nepodařilo celý odeslat. "
    "Zkontrolujte oprávnění bota a spusťte `/aar-summary` znovu."
)
REOPENED = "Hodnocení je znovu otevřené. Uložené odpovědi zůstaly zachované."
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
ANONYMOUS_RATING = "Anonymní hodnocení"
ANONYMOUS_COMMENT = "Anonymní komentář"
CONTINUED = "(pokračování)"

# History
HISTORY_TITLE = "Historie hodnocení misí"
NO_HISTORY = "Zatím nebyla hodnocena žádná mise."
HISTORY_OPEN = "otevřeno"
