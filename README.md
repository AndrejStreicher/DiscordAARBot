# DiscordAARBot

A small Discord bot that collects After Action Reviews for Arma 3 missions. Each
post in a forum channel is one mission. Players rate it in a popup form and write
comments as ordinary messages in the post. Each rating appears in the post under
the player's name, and a manager closes the mission to publish a summary. Everything
players see is in Czech.

One running bot can serve several Discord servers. Each server's admins choose
their own forum and roles inside Discord.

## How it works

1. Someone creates a mission post in the forum. The bot adds an **Ohodnotit misi**
   button (and pings a role, if configured).
2. A player presses the button or types `/aar` and fills in the form:

   | Field | Meaning |
   |---|---|
   | Design mise | Briefing, objectives, story, atmosphere (1–10) |
   | Nepřátelé | Counts, placement, behaviour, difficulty (1–10) |
   | Tempo | Balance of action, travel and waiting (1–10) |
   | Výkon | FPS, desync, bugs (1–10) |

   10 is always the best score.
3. The bot posts the ratings in the mission post, under the player's name.
   Submitting again while the mission is open replaces the old rating: the bot
   edits that message, and the form comes prefilled.
4. Players who want to say more write ordinary messages in the mission post, as
   many as they like. Each message is one comment. Nothing else is needed: no
   command, no prefix.
5. A manager runs `/aar-summary` in the post. The mission closes, the bot posts
   the averages and an AI analysis of the comments, and then locks and closes the
   forum post. After that, only members with **Manage Threads** can reply.

The bot reads the comments from the post when `/aar-summary` runs, so edited and
deleted messages are handled automatically. These messages are not comments:

- messages from bots, including the bot's own rating posts,
- the post's first message, which is the mission author's description,
- empty messages, such as an attachment without text.

Everything else that a person wrote in the post is sent to the AI, which is told to
ignore chatter that is not feedback.

| Command | Who | What it does |
|---|---|---|
| `/aar` | Everyone | Opens the rating form |
| `/aar-summary` | Admins, manager role | Posts the report, then locks and closes the post |
| `/aar-reopen` | Admins, manager role | Unlocks the post and accepts submissions again; nothing is deleted |
| `/aar-setup` | Admins | Sets this server's forum and roles |
| `/aar-settings` | Admins | Shows this server's settings |
| `/aar-reset` | Admins | Removes this server's settings; ratings are kept |

The **overall score** is the average of design, enemies and tempo. Performance
depends largely on hardware and server, so it is shown separately. The report also
states how many comments were analysed.

### Privacy

- Nothing is anonymous: ratings and comments are visible to everyone who can read
  the forum post, under the player's name.
- Only comment texts are sent to OpenRouter: no names, IDs or ratings. A name
  typed inside a comment is sent as written. Every human message in the post is
  sent, including replies between players.
- The bot does not store the comments from the post. It reads them from Discord
  each time a report is made.
- Whoever can read the database file can see all submissions from every server the
  bot serves.

## Setup

You need Python 3.11 or newer.

### 1. Create the Discord application

1. Open the [Discord Developer Portal](https://discord.com/developers/applications)
   and choose **New Application**.
2. On the **Bot** page, press **Reset Token** and copy the token. Treat it like a
   password; if it leaks, reset it.
3. On the same page, under **Privileged Gateway Intents**, turn **Message Content
   Intent** on. The bot needs it to read the players' comments in the mission post.
   Leave the other two intents off. Until it is on, the bot refuses to start and
   logs a message saying so. A bot that is in fewer than 100 servers can use it
   without any approval from Discord.
4. Recommended: so that only you can add the bot to servers, set the install link
   to *None* on the **Installation** page, then turn off **Public Bot** on the
   **Bot** page. With it on, anyone can add the bot, and their reports use your
   OpenRouter credit.

### 2. Invite the bot

Copy the **Application ID** from the **General Information** page into this link
and open it. Repeat for each server you want the bot in:

```
https://discord.com/oauth2/authorize?client_id=APPLICATION_ID&scope=bot+applications.commands&permissions=292057859072
```

| OAuth2 scope | Why |
|---|---|
| `bot` | Adds the bot to your server |
| `applications.commands` | Registers the slash commands |

| Bot permission | Why |
|---|---|
| View Channels | See the forum and its posts |
| Send Messages in Threads | Post the button, ratings and summary |
| Embed Links | Show ratings and the summary |
| Read Message History | Read the comments in a mission post |
| Manage Threads | Lock and close a post after the summary, and undo it |

If the forum is private, also allow the bot's role in the channel's permissions.

### 3. Set up each server

Once the bot is running (step 6 or the deployment sections below), an admin of
each server runs:

```
/aar-setup forum:#feedback manager:@Mission-makers ping:@Players
```

| Option | Required | Meaning |
|---|---|---|
| `forum` | yes | Forum channel where each post is one mission |
| `manager` | no | Role allowed to use `/aar-summary` and `/aar-reopen`; admins always can |
| `ping` | no | Role pinged when a new mission post appears |

Running `/aar-setup` again replaces all three settings, so a role you leave out is
removed. The reply warns you if the bot lacks a permission in the forum. For the
ping to notify people, the role must be mentionable (a setting on the role), or
the bot needs the **Mention @everyone, @here, and All Roles** permission in the
forum.

Until a server is set up, the bot adds no buttons there and its commands ask for
`/aar-setup`.

### 4. Slash command permissions

Members need the **Use Application Commands** permission in the forum to run
`/aar`.

`/aar-setup`, `/aar-settings` and `/aar-reset` are shown only to administrators.
`/aar-summary` and `/aar-reopen` check for the administrator permission or the
manager role every time, so nothing more is required. They still appear in
everyone's command list. To hide them, go to **Server Settings → Integrations**,
select the bot, and limit them to the roles you want. This only narrows access: a
user must pass both Discord's setting and the bot's own check.

Discord does not let ordinary members post in a locked thread, which is likely to
include running commands there. If your manager role should be able to use
`/aar-reopen`, give it **Manage Threads** in the forum.

### 5. Get an OpenRouter key and pick a model

1. Sign up at [openrouter.ai](https://openrouter.ai), add credit if the model you
   choose is paid, and create a key on the **Keys** page. A spending limit on the
   key is a sensible safeguard.
2. Pick a model at [openrouter.ai/models](https://openrouter.ai/models) and copy
   its ID (`vendor/model-name`) into `OPENROUTER_MODEL`.

Choose a model that writes good Czech and follows a JSON output format reliably.
Test it on a real mission and compare the analysis with the comments. Check the
provider's data retention policy too, and restrict providers in OpenRouter's
privacy settings if that matters to you. Free models often have tight rate limits.

The bot works without OpenRouter: the report then says the analysis could not be
generated and still contains the numbers and comments.

### 6. Install and run locally

Windows (PowerShell):

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

```powershell
Copy-Item .env.example .env
```

Fill in `.env`, then start the bot:

```powershell
.venv\Scripts\python -m aarbot
```

Linux or macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env    # then fill it in
.venv/bin/python -m aarbot
```

A successful start logs `Synced 6 slash commands` and `Logged in as ...`. Then
run `/aar-setup` in Discord (step 3). If the commands do not show up, restart your
Discord app.

### Environment variables

These apply to the whole bot. Channels and roles are set with `/aar-setup`.

| Variable | Required | Default |
|---|---|---|
| `DISCORD_TOKEN` | yes | |
| `OPENROUTER_API_KEY` | for AI | |
| `OPENROUTER_MODEL` | for AI | |
| `OPENROUTER_BASE_URL` | no | `https://openrouter.ai/api/v1` |
| `DATABASE_PATH` | no | `data/aar.sqlite3` |

## Deploying on NixOS

The repository contains a package ([nix/package.nix](nix/package.nix)), a service
module ([nix/module.nix](nix/module.nix)) and a flake. You do not need a virtual
environment or a hand-written systemd unit. Create the Discord application and
invite the bot first (steps 1–5 above).

### 1. Put the secrets on the server

Create `/etc/aarbot/secrets.env`:

```
DISCORD_TOKEN=your-token
OPENROUTER_API_KEY=your-key
```

```bash
sudo chown root:root /etc/aarbot/secrets.env
sudo chmod 600 /etc/aarbot/secrets.env
```

Secrets stay in this file. Anything written in your Nix configuration is readable
by every user of the server, so the module refuses secrets in `settings`.

### 2a. With flakes

In your system `flake.nix`:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";
    aarbot.url = "github:AndrejStreicher/DiscordAARBot";
    aarbot.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs = { nixpkgs, aarbot, ... }: {
    nixosConfigurations.myhost = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        ./configuration.nix
        aarbot.nixosModules.default
      ];
    };
  };
}
```

For a private repository, use
`git+ssh://git@github.com/AndrejStreicher/DiscordAARBot` as the URL. Root runs the
rebuild by default, so root needs an SSH key with access.

### 2b. Without flakes

Clone the repository on the server and import the module:

```nix
imports = [ /etc/nixos/DiscordAARBot/nix/module.nix ];
```

### 3. Enable the service

In `configuration.nix`:

```nix
services.aarbot = {
  enable = true;
  environmentFile = "/etc/aarbot/secrets.env";
  settings = {
    OPENROUTER_MODEL = "vendor/model-name";
  };
};
```

Apply the configuration, then run `/aar-setup` in each Discord server:

```bash
sudo nixos-rebuild switch    # with flakes: --flake .#myhost
journalctl -u aarbot -f
```

### Updating, data and backups

- **Update:** `nix flake update aarbot` (or `git pull` without flakes), then
  rebuild. After changing only the secrets file, run
  `sudo systemctl restart aarbot`.
- **Data:** the database is `/var/lib/aarbot/aar.sqlite3`. It survives rebuilds.
- **Backup:**

  ```bash
  sudo nix-shell -p sqlite --run 'sqlite3 /var/lib/aarbot/aar.sqlite3 ".backup /root/aar-backup.sqlite3"'
  ```

The package build runs the test suite, so a failing test stops the rebuild.

## Running on another Linux VPS (systemd)

Run only one copy of the bot per token. Stop your local copy first.

On Debian or Ubuntu, install `python3-venv` first.

```bash
sudo useradd --system --create-home --home-dir /opt/aarbot aarbot
# Copy the project files into /opt/aarbot (scp or rsync), without .venv and data.
sudo chown -R aarbot:aarbot /opt/aarbot
cd /opt/aarbot
sudo -u aarbot python3 -m venv .venv
sudo -u aarbot .venv/bin/python -m pip install -r requirements.txt
sudo -u aarbot cp .env.example .env
sudo -u aarbot nano .env
sudo chmod 600 .env
```

Create `/etc/systemd/system/aarbot.service`:

```ini
[Unit]
Description=Discord AAR bot
Wants=network-online.target
After=network-online.target

[Service]
User=aarbot
WorkingDirectory=/opt/aarbot
ExecStart=/opt/aarbot/.venv/bin/python -m aarbot
Restart=on-failure
RestartSec=30

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now aarbot
journalctl -u aarbot -f     # follow the log
```

To update: copy in the new code, reinstall the requirements, and run
`sudo systemctl restart aarbot`.

**Backups:** all data is in `DATABASE_PATH`. Stop the bot and copy the `data`
directory, or run `sqlite3 data/aar.sqlite3 ".backup backup.sqlite3"` while it
runs.

## Upgrading from the single-server version

`AAR_FORUM_CHANNEL_ID`, `AAR_MANAGER_ROLE_ID` and `AAR_PING_ROLE_ID` are no longer
read; remove them from `.env` or your Nix settings. After updating, run
`/aar-setup` in your server. The database upgrades itself on start and keeps all
missions and ratings. The bot also removes the commands the old version
registered.

## Behaviour worth knowing

- Earlier versions had a comment box in the form. Those comments stay in the
  database and are analysed together with the comments from the post. If one was
  never posted in the thread, the report lists it word for word under its author.
  Comments from the post are counted but not repeated in the report.
- Ratings saved by an even earlier version, which kept them private, are not posted
  retroactively. A rating is posted if its author submits the form again.
- If a player's message is deleted, submitting again posts a new one. Deleting the
  message does not delete the stored rating from the averages.
- The button is added only to posts created while the bot is running and the
  server is set up. In older posts, or after downtime, players can use `/aar`.
- After a server switches to another forum, posts in the old one no longer accept
  ratings or summaries. Switching back restores them.
- A form that is open while the bot restarts cannot be submitted; open it again.
  Saved submissions and the buttons survive restarts.
- If the report cannot be posted or the bot stops midway, the mission stays
  closed and `/aar-summary` can simply be run again. Parts already posted are not
  removed, so delete them by hand if you see duplicates.
- Once a report is posted, use `/aar-reopen` before creating it again. The old
  report stays in the post.
- If the bot lacks **Manage Threads**, the report is still posted and the bot says
  that it could not lock the post. Bots invited before this feature need the
  permission added to their role.
- At most 60,000 characters of comments are sent to the AI. Beyond that, the
  longest comments are shortened for the analysis only.
- If the bot cannot read the post's messages (for example, it lacks **Read Message
  History**), the report is still posted with the numbers and says that the
  comments could not be read. Run `/aar-reopen` and `/aar-summary` again after
  fixing the permission.
- A mission needs at least one rating before it can be summarized, even if players
  wrote comments.

## Development

```
aarbot/
  __main__.py     startup and logging
  config.py       environment variables (operator settings)
  db.py           SQLite schema and queries
  ratings.py      categories and statistics
  openrouter.py   AI analysis
  report.py       report embeds and message splitting
  ui.py           rating form and button
  bot.py          commands and events
  texts.py        all Czech texts
tests/
nix/              NixOS package and service module
flake.nix
```

Dependencies are listed in `requirements.txt`, `pyproject.toml` and
`nix/package.nix`. Change them together. NixOS provides `discord.py` 2.6.4, so
avoid features that need a newer version.

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

```powershell
.venv\Scripts\python -m pytest
```

The tests replace Discord with mocks and OpenRouter with a local fake server, so
they need no tokens. Check changes to the form or commands on a test server too.

Renaming a label in `texts.py` or `ratings.py` is safe. Adding or removing a
rating category also changes the database table, which the bot does not migrate.
