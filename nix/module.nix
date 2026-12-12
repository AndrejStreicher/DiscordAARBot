{ config, lib, pkgs, ... }:

let
  cfg = config.services.aarbot;
  stateDir = "/var/lib/aarbot";
  secretNames = [ "DISCORD_TOKEN" "OPENROUTER_API_KEY" ];
in
{
  options.services.aarbot = {
    enable = lib.mkEnableOption "the Discord After Action Review bot";

    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.callPackage ./package.nix { };
      defaultText = lib.literalExpression "pkgs.callPackage ./package.nix { }";
      description = "The bot package to run.";
    };

    environmentFile = lib.mkOption {
      # A string, not a path: a path literal would be copied into the Nix store.
      type = lib.types.str;
      example = "/etc/aarbot/secrets.env";
      description = ''
        Absolute path on the server to a file with DISCORD_TOKEN and
        OPENROUTER_API_KEY, one NAME=value per line. systemd reads it as root.
      '';
    };

    settings = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
      example = {
        OPENROUTER_MODEL = "vendor/model-name";
      };
      description = ''
        Non-secret environment variables. These end up in the world-readable Nix
        store, so secrets are rejected here. Channels and roles are not set here:
        each server's admins use /aar-setup in Discord.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = lib.all (name: !(cfg.settings ? ${name})) secretNames;
        message = "services.aarbot.settings must not contain secrets; put them in environmentFile.";
      }
      {
        assertion = lib.hasPrefix "/" cfg.environmentFile;
        message = "services.aarbot.environmentFile must be an absolute path.";
      }
    ];

    systemd.services.aarbot = {
      description = "Discord After Action Review bot";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];

      # Window must exceed RestartSec * startLimitBurst so a crash loop trips
      # the limit instead of burning through Discord's 1000-identifies/day cap.
      startLimitIntervalSec = 600;
      startLimitBurst = 5;

      environment = { DATABASE_PATH = "${stateDir}/aar.sqlite3"; } // cfg.settings;

      serviceConfig = {
        ExecStart = lib.getExe cfg.package;
        EnvironmentFile = cfg.environmentFile;
        Restart = "on-failure";
        RestartSec = 30;
        # EX_CONFIG (78): stop immediately on missing config, bad token, or missing intents.
        RestartPreventExitStatus = 78;

        DynamicUser = true;
        StateDirectory = "aarbot";
        StateDirectoryMode = "0700";
        WorkingDirectory = stateDir;
        UMask = "0077";

        # Hardening: the bot only needs the network and its state directory.
        CapabilityBoundingSet = "";
        LockPersonality = true;
        NoNewPrivileges = true;
        PrivateDevices = true;
        PrivateTmp = true;
        ProtectClock = true;
        ProtectControlGroups = true;
        ProtectHome = true;
        ProtectHostname = true;
        ProtectKernelLogs = true;
        ProtectKernelModules = true;
        ProtectKernelTunables = true;
        ProtectSystem = "strict";
        RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" "AF_NETLINK" ];
        RestrictNamespaces = true;
        RestrictRealtime = true;
        RestrictSUIDSGID = true;
        SystemCallArchitectures = "native";
        SystemCallFilter = [ "@system-service" ];
      };
    };
  };
}
