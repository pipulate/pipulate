# Edit this configuration file to define what should be installed on
# your system.  Help is available in the configuration.nix(5) man page
# and in the NixOS manual (accessible by running ‘nixos-help’).

{ config, pkgs, ... }:

let
  # Sovereign /tip/<id> Patronage & Agentic Commerce Switchboard (P0.94).
  # Swap either URL to a live Stripe Payment Link (e.g. "https://buy.stripe.com/<id>")
  # or Ko-fi / Square link at any time; client_reference_id is passed automatically.
  tipJukeboxCheckoutUrl = "https://mikelev.in/patronage/";
  tipOpticsCheckoutUrl = "https://mikelev.in/patronage/";

  # HarfBuzz grapheme-shaping stage terminal config (ligates Regional Indicator flag pairs + seamless LED blocks)
  honeybotKittyConf = pkgs.writeText "honeybot-kitty.conf" ''
    font_family DejaVu Sans Mono
    bold_font auto
    italic_font auto
    bold_italic_font auto
    font_size 9.0
    disable_ligatures never
    hide_window_decorations yes
    window_padding_width 0
    background #000000
    enable_audio_bell no
    confirm_os_window_close 0
    mouse_hide_wait -1
    update_check_interval 0
    linux_display_server x11
  '';

  teapotBanner = builtins.concatStringsSep "\\n" [
    "418 I'm a Teapot (RFC 9110 Section 15.5.19) -- HONEYBOT A.I. FISHTANK"
    "====================================================================="
    "   _...._     Never gonna give you shell,"
    " .'      '.   Never gonna run PHP,"
    "|  o    o  |  Never gonna leave .env lying around and desert you!"
    " '.______.'==c"
    ""
    "YOU JUST GOT RICKROLLED ON LIVE YOUTUBE:"
    "  Unmasked IP : $remote_addr"
    "  Target Probe: $host$request_uri"
    "  Timestamp   : $time_iso8601"
    "  Live Stream : https://www.youtube.com/MikeLevin/live"
    ""
    "This is a declarative NixOS static appliance (zero PHP, WP, or SQL)."
    "Your probe just flashed crimson on our 24/7 broadcast & VOD archive."
    ""
  ];

  withTeapotNginx = nginxCfg: nginxCfg // {
    virtualHosts = builtins.mapAttrs (_: vhost: vhost // {
      extraConfig = (vhost.extraConfig or "") + ''
        error_page 418 @teapot_rickroll;
        if ($is_pirate_probe) {
          return 418;
        }
      '';
      locations = (vhost.locations or {}) // {
        "@teapot_rickroll" = {
          extraConfig = ''
            default_type "text/plain; charset=utf-8";
            add_header Cache-Control "no-store" always;
            add_header X-Rickrolled "RFC-9110-418-Honeybot-Fishtank" always;
            return 418 "${teapotBanner}";
          '';
        };
      };
    }) (nginxCfg.virtualHosts or {});
  };
in

{
  imports =
    [ # Include the results of the hardware scan.
      ./hardware-configuration.nix
      ./secrets.nix
    ];

  # Enable Flakes and the new Nix Command Line Tool
  nix.settings.experimental-features = [ "nix-command" "flakes" ];

  # Garbage Collection
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 4d";
  };
  
  # Optimize Store (Hard-link identical files to save space)
  nix.settings.auto-optimise-store = true;

  # Bootloader.
  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;

  networking.hostName = "honeybot"; # Define your hostname.
  # networking.wireless.enable = true;  # Enables wireless support via wpa_supplicant.

  # DNS Overrides: Map public domains to localhost to avoid Hairpin NAT issues
  networking.hosts = {
    "127.0.0.1" = [
      "mikelev.in" ("www." + "mikelev.in")
      "pipulate.com" ("www." + "pipulate.com")
      "pipulate.org" ("www." + "pipulate.org")
      "npvg.org" ("www." + "npvg.org")
      "lpvg.org" ("www." + "lpvg.org")
      "qamy.ai" ("www." + "qamy.ai")
      "levinix.org" ("www." + "levinix.org")
      "levinix.com" ("www." + "levinix.com")
      "levinux.com" ("www." + "levinux.com")
      "sunpug.io" ("www." + "sunpug.io")
      "guerillatech.com" ("www." + "guerillatech.com")
      "rfc9110.org" ("www." + "rfc9110.org")
      "rfc9110.com" ("www." + "rfc9110.com")
      "rfc9110.io" ("www." + "rfc9110.io")
      "rfc9111.io" ("www." + "rfc9111.io")
      "rfc9111.com" ("www." + "rfc9111.com")
      "rfc9111.org" ("www." + "rfc9111.org")
      "mike-levin.com" ("www." + "mike-levin.com")
      "mikelevinseo.com" ("www." + "mikelevinseo.com")
    ];
  };

  # Allow Nginx to read files in /home/mike
  systemd.services.nginx.serviceConfig.ProtectHome = "read-only";

  # 2. THE INSOMNIA (Server Mode)
  # Prevent the laptop from sleeping when you close the lid
  services.logind.settings.Login = {
    HandleLidSwitch = "ignore";
    HandleLidSwitchExternalPower = "ignore";
  };

  # THE JOURNAL GOVERNOR
  # The gauge revealed journald (1G) is 6x larger than honeybot.db (160M).
  # Bound it explicitly instead of trusting the 10%-of-disk default.
  services.journald.extraConfig = ''
    SystemMaxUse=512M
  '';
  
  # Optional: Nuclear option to prevent sleep entirely (Good for servers)
  systemd.targets.sleep.enable = false;
  systemd.targets.suspend.enable = false;
  systemd.targets.hibernate.enable = false;
  systemd.targets.hybrid-sleep.enable = false;

  # ENSURE NGINX CAN WALK TO HOME
  # 'd' creates, 'z' adjusts mode of existing lines.
  # 'x' = mode, 'mike' = user, 'users' = group, '0711' = rwx--x--x
  # We want 711 (rwx--x--x) so 'other' can traverse but not list.
  systemd.tmpfiles.rules = [
    # path          mode user group age argument
    "d /home/mike                  0711 mike users -"
    "d /home/mike/www              0755 mike users -"
    "d /home/mike/www/shared_audio 0755 mike users -"
    "d /home/mike/www/shared_audio/patronage 0755 mike users -"
  ];

  # Hardware Acceleration
  hardware.graphics = {
    enable = true;
    extraPackages = with pkgs; [
      intel-media-driver # For Broadwell+ (Ice Lake needs this)
      intel-vaapi-driver # Fallback
      libvdpau-va-gl
    ];
  };

  # Force applications to find the drivers
  environment.sessionVariables = {
    LIBVA_DRIVER_NAME = "iHD"; # Force the Intel Media Driver (modern)
    # Or try "i965" if you are on older hardware, but i5-1035G7 is Ice Lake, so iHD is correct.
  };

  # Configure network proxy if necessary
  # networking.proxy.default = "http://user:password@proxy:port/";
  # networking.proxy.noProxy = "127.0.0.1,localhost,internal.domain";

  # Enable networking
  networking.networkmanager.enable = true;

  # Set your time zone.
  time.timeZone = "America/New_York";

  # Select internationalisation properties.
  i18n.defaultLocale = "en_US.UTF-8";

  i18n.extraLocaleSettings = {
    LC_ADDRESS = "en_US.UTF-8";
    LC_IDENTIFICATION = "en_US.UTF-8";
    LC_MEASUREMENT = "en_US.UTF-8";
    LC_MONETARY = "en_US.UTF-8";
    LC_NAME = "en_US.UTF-8";
    LC_NUMERIC = "en_US.UTF-8";
    LC_PAPER = "en_US.UTF-8";
    LC_TELEPHONE = "en_US.UTF-8";
    LC_TIME = "en_US.UTF-8";
  };

  # Declarative Broadcast Typography & Color Flag Emoji Stack
  fonts = {
    enableDefaultPackages = true;
    packages = with pkgs; [
      dejavu_fonts
      noto-fonts-color-emoji
    ];
    fontconfig.defaultFonts = {
      monospace = [ "DejaVu Sans Mono" ];
      emoji = [ "Noto Color Emoji" ];
    };
  };

  # Enable the X11 windowing system.
  services.xserver.enable = true;

  # Enable the GNOME Display Manager + XFCE Desktop Environment.
  services.displayManager.gdm.enable = true;
  services.xserver.desktopManager.xfce.enable = true;
  services.displayManager.gdm.wayland = false; # <--- CRITICAL: Force X11 for automation

  # Remote Desktop - Debug Mode
  services.xrdp.enable = true;
  services.xrdp.openFirewall = true;
  services.xrdp.defaultWindowManager = "${pkgs.writeShellScript "start-xfce-debug" ''
    # Redirect ALL output to a log file we can read
    exec > /tmp/xrdp-debug.log 2>&1
    set -x

    echo "=== STARTING XRDP SESSION ==="
    echo "User: $USER"
    echo "Path: $PATH"
    
    # Force X11 Environment
    export XDG_SESSION_TYPE=x11
    export GDK_BACKEND=x11
    export DESKTOP_SESSION=xfce
    export XDG_CURRENT_DESKTOP=XFCE
    
    # Check if the binary exists
    if [ -f "${pkgs.xfce.xfce4-session}/bin/startxfce4" ]; then
        echo "Binary found. Launching..."
        ${pkgs.xfce.xfce4-session}/bin/startxfce4
    else
        echo "CRITICAL ERROR: startxfce4 not found!"
        # Keep session open so we can see the error if we had a window
        sleep 30
    fi
  ''}";

  # Configure keymap in X11
  services.xserver.xkb = {
    layout = "us";
    variant = "";
  };

  # Enable CUPS to print documents.
  services.printing.enable = true;

  # Enable sound with pipewire.
  services.pulseaudio.enable = false;
  security.rtkit.enable = true;
  services.pipewire = {
    enable = true;
    alsa.enable = true;
    alsa.support32Bit = true;
    pulse.enable = true;
    # If you want to use JACK applications, uncomment this
    #jack.enable = true;

    # use the example session manager (no others are packaged yet so this is enabled by default,
    # no need to redefine it in your config for now)
    #media-session.enable = true;
  };

  # Enable touchpad support (enabled default in most desktopManager).
  # services.xserver.libinput.enable = true;

  # 1. Enable OpenSSH
  services.openssh = {
    enable = true;
    settings = {
      # HARDENING: Disable password login immediately. 
      # This is crucial for a machine that will eventually face the web.
      PasswordAuthentication = false;
      PermitRootLogin = "no";
    };
  };

  # 2. Open the Firewall for SSH
  networking.firewall.allowedTCPPorts = [ 22 80 443 ];

  # ACME (Let's Encrypt) Automated Certs
  security.acme = {
    acceptTerms = true;
    defaults.email = "miklevin@gmail.com"; # Required for renewal alerts
  };

  # Nginx System Service
  services.nginx = withTeapotNginx {
    enable = true;
    recommendedGzipSettings = true;
    recommendedOptimisation = true;
    recommendedProxySettings = true;
    recommendedTlsSettings = true; 

    # ✅ THE NIXOS WAY: Add the memory buckets here as native attributes
    mapHashBucketSize = 256;
    mapHashMaxSize = 65536;

    # THE NEW TELEMETRY LOG FORMAT
    commonHttpConfig = ''
      log_format ai_tracker '$remote_addr - $remote_user [$time_local] '
                            '"$request" $status $body_bytes_sent '
                            '"$http_referer" "$http_user_agent" '
                            'Accept:"$http_accept" MarkdownServed:$serve_markdown '
                            'Host:"$host" '
                            'Sig:"$http_signature_agent"';
      access_log /var/log/nginx/access.log ai_tracker;
    '';

    # 1. THE SENSOR: Read the Accept header and define the MIME type
      appendHttpConfig = ''
      # 1. The Missing Map: Define $serve_markdown from Accept header + URI shape
      # Guard explicit file endpoints (.txt, .xml, .json, .ico, .sh, .zip, .rot)
      # so /llms.txt and /robots.txt never rewrite to .../index.md on any door.
      map "$http_accept:$uri" $serve_markdown {
          default 0;
          "~*text/markdown:.*\.(?:txt|xml|json|ico|png|jpg|jpeg|svg|gif|webp|css|js|sh|zip|rot|mp3|wav|ogg|m4a|mp4|webm)$" 0;
          "~*text/markdown:" 1;
      }

      # 1b. Teach Nginx that .md is text/markdown. mime.types has no entry for
      # it, so without this the served file falls back to
      # application/octet-stream no matter what the negotiation logic below does.
      types {
          text/markdown md;
      }

      # 1c. THE NPVG DOOR: one URL, two bodies. A terminal client (curl,
      # wget) gets the installer; every other agent gets the page. Read by
      # the "= /" location of virtualHosts."npvg.org" and virtualHosts."qamy.ai", nowhere else.
      map $http_user_agent $npvg_index {
          default    /index.html;
          "~*^curl"  /install.sh;
          "~*^wget"  /install.sh;
      }

      # 2. THE GHOST CATCHER: Normalize /path, /path/, and /path/index.md once,
      # then resolve redirects in O(1) via Nginx's exact-match hash table.
      map $uri $redirect_key {
          default                       $uri;
          "~^(?<base>/.+?)/index\.md$"  $base;
          "~^(?<base>/.+?)/+$"          $base;
      }
      map $redirect_key $new_uri {
          include /home/mike/www/mikelev.in/_site/redirects*.map;
      }

      # 2b. THE TEAPOT RICKROLL SENSOR (RFC 9110 Section 15.5.19 HTTP 418):
      map $request_method $pirate_method {
          default 1;
          GET     0;
          HEAD    0;
          OPTIONS 0;
      }
      map $uri $pirate_uri {
          default $pirate_method;
          "~*(?:^|/)(?:wp-(?:admin|login|content|includes|json|config|blog|themes|cron|signup|trackback)|phpmyadmin|pma|myadmin|mysql|adminer|dbadmin|cgi-bin|vendor/phpunit|boaform|hnap1|actuator|geoserver|solr|evox|autodiscover|owa|ecp|api/session/properties|v2/_catalog|debug/default/view|telescope/requests|server-status|server-info|login\.action|eval-stdin|shell|alfa|_profiler|jmx-console|invoker)(?:$|/|\.)" 1;
          "~*(?:^|/)\.(?:env(?:$|[._/-])|git(?:$|/|modules\b|ignore\b|attributes\b|config\b|-credentials\b)|aws(?:$|/)|ssh(?:$|/)|DS_Store(?:$|/)|htaccess(?:$|[._/-])|htpasswd(?:$|[._/-])|svn(?:$|/)|hg(?:$|/)|bzr(?:$|/)|vscode(?:$|/)|idea(?:$|/)|dockerenv(?:$|/)|npmrc(?:$|/)|pypirc(?:$|/)|netrc(?:$|/)|bash_history(?:$|/)|well-known/(?:alfacgiapi|security\.txt\.bak))" 1;
          "~*(?:^|/)(?:_darcs(?:$|/)|cvs/(?:root|entries|repository)(?:$|/)|(?:env(?:\.[a-z0-9_-]+)?|env-config|runtime-env)\.(?:js|json|yml|yaml|txt|xml)(?:$|/)|app/etc/local\.xml(?:$|/)|config/(?:database|secrets)\.ya?ml(?:$|/)|sftp-config\.json(?:$|/)|web\.config(?:$|/))" 1;
          "~*(?:/xmlrpc\.php|\.\./|%2e%2e|\.(?:php[0-9]?|phtml|phar|asp|aspx|ashx|jsp|jspx|cgi|cfm|env|sql|bak|old|orig|ini|swp)(?:$|/))" 1;
      }
      map $http_user_agent $is_pirate_probe {
          default $pirate_uri;
          "~*\b(?:sqlmap|nikto|nmap|masscan|zgrab|nuclei|gobuster|dirbuster|feroxbuster|wpscan|acunetix|nessus)\b" 1;
      }

      # 2c. SOVEREIGN AGENTIC PATRONAGE SWITCHBOARD (/tip/<id> & /tip/optics):
      # Off-git checkout URLs load via patronage_*.map (~/.config/pipulate/patronage.json).
      map $http_accept $tip_wants_json {
          default                0;
          "~*application/json"   1;
      }
      map $arg_ref $tip_safe_ref {
          default                     "";
          "~^([A-Za-z0-9_-]{1,32})$"  $1;
      }
      map $tip_sku $tip_id {
          default   $tip_sku;
          ""        "general";
      }
      map $tip_id $tip_kind {
          default   "jukebox";
          "optics"  "optics";
      }
      map $tip_id $tip_sku_code {
          default    "MIKELEVIN-$tip_id";
          "general"  "MIKELEVIN-GENERAL";
          "optics"   "SUNPUG-911-OPTICS";
      }
      map "$tip_id:$tip_safe_ref" $tip_crefid_val {
          default          $tip_sku_code;
          "~^optics:(.+)$" "SUNPUG-911-OPTICS-$1";
      }
      map $tip_id $tip_amount_usd {
          default   "5.00";
          "optics"  "250.00";
      }
      map $tip_kind $tip_configured_url {
          default   "";
          include /home/mike/www/shared_audio/patronage/patronage_*.map;
      }
      map "$tip_kind:$tip_configured_url" $tip_base_url {
          default     $tip_configured_url;
          "jukebox:"  "${tipJukeboxCheckoutUrl}";
          "optics:"   "${tipOpticsCheckoutUrl}";
      }
      map $tip_base_url $tip_crefid_head {
          default   "?client_reference_id=";
          "~*\?"    "&client_reference_id=";
      }
      map $tip_id $tip_redirect_url {
          default   "$tip_base_url$tip_crefid_head$tip_crefid_val&sku=$tip_sku_code&id=$tip_id&amount=$tip_amount_usd&ref=$tip_safe_ref";
      }

      # 3. The Log Format (which you already have, causing the error)
      log_format custom_format '$remote_addr - - [$time_local] "$request" $status $body_bytes_sent "$http_referer" "$http_user_agent" Accept:"$http_accept" MarkdownServed:$serve_markdown';
    '';

    # THE NPVG PAD (2026-09-13). HTTP closed in the morning, TLS by noon.
    # $npvg_index selects /install.sh for curl/wget and /index.html otherwise,
    # and with the 80-to-443 redirect switched on that negotiation lives ONLY
    # on the 443 server: the port-80 server the module generates is a bare
    # 301 plus the acme-challenge location, so curl -fsSL http://... still
    # lands the script by following the redirect. The certificate covers the
    # apex and the serverAliases entry (the module passes aliases as extra
    # domain names) and is ordered by HTTP-01 through the SHARED
    # /var/lib/acme/acme-challenge webroot mikelev.in already uses. Shared on
    # purpose: one lego, one nginx, one token filename per order, nothing to
    # isolate and no second authority to keep in sync.
    # KNOWN SEAM, left alone here: the generated port-80 redirect carries no
    # extraConfig, so its 301s log to the shared access.log with no host
    # column, exactly as mikelev.in's own redirects do. npvg.access.log holds
    # the 443 side, which is where the body ships and where the funnel reads.
    # VANTAGE IS PART OF THE RECEIPT: verify on the box (loopback, hostname
    # kept with --resolve) and from cellular; LAN-to-public-IP hits the router.
    # WITNESSED 2026-09-13 (deed foo-e6dc53f0-1371): loopback on both names
    # read CN=npvg.org, a Let's Encrypt issuer, verified, HTTP/2 200; a
    # cellular Safari GET over h2 answered 200; the port-80 301s landed in
    # the shared log and the 443 bodies here; the renew timer is armed.
    virtualHosts."npvg.org" = {
      forceSSL = true;      # port 80 becomes a 301; the door moves to 443
      enableACME = true;    # HTTP-01 via the shared acme-challenge webroot
      serverAliases = [ "www.npvg.org" ];
      root = "/home/mike/www/npvg.org";
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/npvg.access.log ai_tracker;
      '';

      # THE DOOR: only the bare path negotiates by client.
      locations."= /" = {
        extraConfig = ''
          add_header Vary "Accept, User-Agent" always;
          types {
              text/html          html;
              text/markdown      md;
              text/x-shellscript sh;
          }
          # THE STAMP (2026-09-14). install.sh carries one contiguous
          # placeholder for its default folder name and falls back to
          # "pipulate" when the placeholder arrives untouched. This door
          # rewrites it to "npvg" in the served body, so one file on disk
          # installs to ~/npvg from here and to ~/pipulate from the other
          # door, which has no such filter. sub_filter_types is required
          # because the module filters text/html alone by default, and the
          # types block above serves the script as text/x-shellscript.
          # sub_filter_once off replaces the contiguous spelling wherever
          # it appears and can never reach the split spelling the script
          # compares against. Witnessed 2026-09-14: the running
          # nginx-1.28.0 reports http_sub_module compiled in.
          sub_filter_types text/x-shellscript;
          sub_filter_once off;
          sub_filter '__INSTALL_DEFAULT_NAME__' 'npvg';
          if ($serve_markdown) {
              rewrite ^ /index.md break;
          }
          try_files $npvg_index /index.md =404;
        '';
      };

      locations."/" = {
        extraConfig = ''
          if ($new_uri) {
              return 301 https://mikelev.in$new_uri;
          }
          if (!-e $request_filename) {
              return 301 https://mikelev.in$request_uri;
          }
          try_files $uri $uri/index.html =404;
        '';
      };
    };

    # THE QAMY DOOR (2026-09-29). npvg.org's door with its name and alias,
    # its log, its root and its stamp changed, nothing else: the same
    # $npvg_index map (a function of the client, not the host), the same
    # shared acme-challenge webroot, its own certificate and its own log.
    # The body is its own tree under /home/mike/www so the two doors
    # diverge by rsync alone, never by rebuild. THE DOOR NAMES THE FOLDER
    # (2026-09-14): the stamp qamy picks install.sh's qamy row, which names
    # the folder qamyai, so the one-liner from this door lands in ~/qamyai.
    # The stamp mechanics are documented once, on npvg.org's door above.
    virtualHosts."qamy.ai" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ "www.qamy.ai" ];
      root = "/home/mike/www/qamy.ai";
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/qamy.access.log ai_tracker;
      '';

      locations."= /" = {
        extraConfig = ''
          add_header Vary "Accept, User-Agent" always;
          types {
              text/html          html;
              text/markdown      md;
              text/x-shellscript sh;
          }
          sub_filter_types text/x-shellscript;
          sub_filter_once off;
          sub_filter '__INSTALL_DEFAULT_NAME__' 'qamy';
          if ($serve_markdown) {
              rewrite ^ /index.md break;
          }
          try_files $npvg_index /index.md =404;
        '';
      };

      locations."/" = {
        extraConfig = ''
          if ($new_uri) {
              return 301 https://mikelev.in$new_uri;
          }
          if (!-e $request_filename) {
              return 301 https://mikelev.in$request_uri;
          }
          try_files $uri $uri/index.html =404;
        '';
      };
    };

    # THE LEVINIX DOOR (2026-10-21): Target 4 in blogs.nix (WORA Nix Flake
    # Magic-Cookie packaging). Combines the curl/wget installer door
    # ($npvg_index stamped to 'levinix') with RFC 9110 Accept: text/markdown
    # negotiation (index.md) and browser HTML (index.html).
    virtualHosts."levinix.org" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "levinix.org") ];
      root = "/home/mike/www/levinix.org";
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/levinix.access.log ai_tracker;
      '';

      locations."= /" = {
        extraConfig = ''
          add_header Vary "Accept, User-Agent" always;
          types {
              text/html          html;
              text/markdown      md;
              text/x-shellscript sh;
          }
          sub_filter_types text/x-shellscript;
          sub_filter_once off;
          sub_filter '__INSTALL_DEFAULT_NAME__' 'levinix';
          if ($serve_markdown) {
              rewrite ^ /index.md break;
          }
          try_files $npvg_index /index.md =404;
        '';
      };

      locations."/" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          if ($new_uri) {
              return 301 https://mikelev.in$new_uri;
          }
          if (!-e $request_filename) {
              return 301 https://mikelev.in$request_uri;
          }
          if ($serve_markdown) {
              rewrite ^(.*)/$ $1/index.md break;
              rewrite ^(.*[^/])$ $1/index.md break;
          }
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
    };

    # THE GUERILLATECH DOOR (2026-10-25): Target 5 in blogs.nix (Nix vs. Docker
    # for DIY Home-Hosting & AI-Bot Observatories).
    virtualHosts."guerillatech.com" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "guerillatech.com") ];
      root = "/home/mike/www/guerillatech.com";
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/guerillatech.access.log ai_tracker;
      '';
      locations."= /" = {
        extraConfig = ''
          add_header Vary "Accept, User-Agent" always;
          types {
              text/html          html;
              text/markdown      md;
              text/x-shellscript sh;
          }
          sub_filter_types text/x-shellscript;
          sub_filter_once off;
          sub_filter '__INSTALL_DEFAULT_NAME__' 'guerillatech';
          if ($serve_markdown) {
              rewrite ^ /index.md break;
          }
          try_files $npvg_index /index.md =404;
        '';
      };
      locations."/" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          if ($new_uri) {
              return 301 https://mikelev.in$new_uri;
          }
          if (!-e $request_filename) {
              return 301 https://mikelev.in$request_uri;
          }
          if ($serve_markdown) {
              rewrite ^(.*)/$ $1/index.md break;
              rewrite ^(.*[^/])$ $1/index.md break;
          }
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
    };

    # THE RFC 9110 DOOR (2026-10-25): Target 6 in blogs.nix (Proactive HTTP
    # Content Negotiation for the Semantic Internet).
    virtualHosts."rfc9110.org" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "rfc9110.org") ];
      root = "/home/mike/www/rfc9110.org";
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/rfc9110.access.log ai_tracker;
      '';
      locations."= /" = {
        extraConfig = ''
          add_header Vary "Accept, User-Agent" always;
          types {
              text/html          html;
              text/markdown      md;
              text/x-shellscript sh;
          }
          sub_filter_types text/x-shellscript;
          sub_filter_once off;
          sub_filter '__INSTALL_DEFAULT_NAME__' 'rfc9110';
          if ($serve_markdown) {
              rewrite ^ /index.md break;
          }
          try_files $npvg_index /index.md =404;
        '';
      };
      locations."/" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          if ($serve_markdown) {
              rewrite ^(.*)/$ $1/index.md break;
              rewrite ^(.*)/([^/.]+)$ $1/$2/index.md break;
          }
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
    };

    # THE RFC 9111 DOOR (2026-10-25): Target 7 in blogs.nix (Retiring wasteful
    # pre-render solutions via Vary: Accept, User-Agent edge caching).
    virtualHosts."rfc9111.io" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "rfc9111.io") ];
      root = "/home/mike/www/rfc9111.io";
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/rfc9111.access.log ai_tracker;
      '';
      locations."= /" = {
        extraConfig = ''
          add_header Vary "Accept, User-Agent" always;
          types {
              text/html          html;
              text/markdown      md;
              text/x-shellscript sh;
          }
          sub_filter_types text/x-shellscript;
          sub_filter_once off;
          sub_filter '__INSTALL_DEFAULT_NAME__' 'rfc9111';
          if ($serve_markdown) {
              rewrite ^ /index.md break;
          }
          try_files $npvg_index /index.md =404;
        '';
      };
      locations."/" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          if ($serve_markdown) {
              rewrite ^(.*)/$ $1/index.md break;
              rewrite ^(.*)/([^/.]+)$ $1/$2/index.md break;
          }
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
    };

    # THE SUNPUG DOOR (2026-10-24): SVNPvg -> SUNPug (the friendly vampire /
    # Roman pugio sidearm). Combines the curl/wget installer door ($npvg_index
    # stamped to 'sunpug') with RFC 9110 Accept: text/markdown negotiation
    # (index.md) and browser HTML (index.html).
    virtualHosts."sunpug.io" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "sunpug.io") ];
      root = "/home/mike/www/sunpug.io";
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/sunpug.access.log ai_tracker;
      '';
      locations."= /" = {
        extraConfig = ''
          add_header Vary "Accept, User-Agent" always;
          types {
              text/html          html;
              text/markdown      md;
              text/x-shellscript sh;
          }
          sub_filter_types text/x-shellscript;
          sub_filter_once off;
          sub_filter '__INSTALL_DEFAULT_NAME__' 'sunpug';
          if ($serve_markdown) {
              rewrite ^ /index.md break;
          }
          try_files $npvg_index /index.md =404;
        '';
      };
      locations."^~ /audio/" = {
        extraConfig = ''
          alias /home/mike/www/shared_audio/;
          types {
              audio/mpeg       mp3;
              application/json json;
          }
          default_type application/octet-stream;
        '';
      };
      locations."= /brain.zip" = {
        extraConfig = "alias /home/mike/www/qamy.ai/brain.zip;";
      };
      locations."= /stories" = {
        return = "301 https://sunpug.io/stories/";
      };
      locations."= /tip" = {
        extraConfig = ''
          add_header Cache-Control "no-store, no-cache, must-revalidate" always;
          add_header X-Robots-Tag "noindex, nofollow" always;
          return 302 https://mikelev.in$request_uri;
        '';
      };
      locations."^~ /tip/" = {
        extraConfig = ''
          add_header Cache-Control "no-store, no-cache, must-revalidate" always;
          add_header X-Robots-Tag "noindex, nofollow" always;
          return 302 https://mikelev.in$request_uri;
        '';
      };
      locations."^~ /stories/" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          if ($serve_markdown) {
              rewrite ^(.*)/$ $1/index.md break;
              rewrite ^(.*)/([^/.]+)$ $1/$2/index.md break;
          }
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
      locations."/" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          if ($new_uri) {
              return 302 https://mikelev.in$new_uri;
          }
          if (!-e $request_filename) {
              return 302 https://mikelev.in$request_uri;
          }
          if ($serve_markdown) {
              rewrite ^(.*)/$ $1/index.md break;
              rewrite ^(.*[^/])$ $1/index.md break;
          }
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
    };
    # THE PIPULATE.COM SUN PUG DOOR (2026-11-08): Converts pipulate.com from
    # GitHub Pages to a home-hosted Tri-Modal door on Honeybot. Serves
    # install.sh to curl/wget at bare /, index.md to Accept: text/markdown
    # agents, index.html to browsers, and static key.rot / AUDIT.md /
    # AI_CONTEXT.md / install.sh at their direct paths.
    virtualHosts."pipulate.com" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "pipulate.com") ];
      root = "/home/mike/www/pipulate.com";
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/pipulate.access.log ai_tracker;
      '';
      locations."= /" = {
        extraConfig = ''
          add_header Vary "Accept, User-Agent" always;
          types {
              text/html          html;
              text/markdown      md;
              text/x-shellscript sh;
          }
          sub_filter_types text/x-shellscript;
          sub_filter_once off;
          sub_filter '__INSTALL_DEFAULT_NAME__' 'pipulate';
          if ($serve_markdown) {
              rewrite ^ /index.md break;
          }
          try_files $npvg_index /index.md =404;
        '';
      };
      locations."/" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          if ($new_uri) {
              return 301 https://mikelev.in$new_uri;
          }
          if (!-e $request_filename) {
              return 301 https://mikelev.in$request_uri;
          }
          if ($serve_markdown) {
              rewrite ^(.*)/$ $1/index.md break;
              rewrite ^(.*[^/])$ $1/index.md break;
          }
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
    };

    # THE PIPULATE.ORG REDIRECT: 301s to pipulate.com while logging to the HUD.
    virtualHosts."pipulate.org" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "pipulate.org") ];
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/pipulate.access.log ai_tracker;
      '';
      locations."/" = {
        return = "301 https://pipulate.com$request_uri";
      };
    };

    # THE LPVG.ORG REDIRECT: 301s the legacy LPvg acronym to NPvg (npvg.org).
    virtualHosts."lpvg.org" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "lpvg.org") ];
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/npvg.access.log ai_tracker;
      '';
      locations."/" = {
        return = "301 https://npvg.org$request_uri";
      };
    };

    # THE MIKE-LEVIN.COM & MIKELEVINSEO.COM REDIRECTS: Retire GitHub Pages
    # legacy domains into canonical mikelev.in while logging hits on the HUD.
    virtualHosts."mike-levin.com" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "mike-levin.com") ];
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
      '';
      locations."/" = {
        return = "301 https://mikelev.in$request_uri";
      };
    };

    virtualHosts."mikelevinseo.com" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "mikelevinseo.com") ];
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
      '';
      locations."/" = {
        return = "301 https://mikelev.in$request_uri";
      };
    };

    # THE RFC 9110 SIBLING REDIRECTS (.com / .io -> .org)
    virtualHosts."rfc9110.com" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "rfc9110.com") ];
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/rfc9110.access.log ai_tracker;
      '';
      locations."/" = {
        return = "301 https://rfc9110.org$request_uri";
      };
    };

    virtualHosts."rfc9110.io" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "rfc9110.io") ];
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/rfc9110.access.log ai_tracker;
      '';
      locations."/" = {
        return = "301 https://rfc9110.org$request_uri";
      };
    };

    # THE RFC 9111 SIBLING REDIRECTS (.com / .org -> .io)
    virtualHosts."rfc9111.com" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "rfc9111.com") ];
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/rfc9111.access.log ai_tracker;
      '';
      locations."/" = {
        return = "301 https://rfc9111.io$request_uri";
      };
    };

    virtualHosts."rfc9111.org" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "rfc9111.org") ];
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/rfc9111.access.log ai_tracker;
      '';
      locations."/" = {
        return = "301 https://rfc9111.io$request_uri";
      };
    };

    # THE LEVINIX.COM REDIRECT (2026-10-23): Retires the .com in favor of the
    # non-commercial .org Commons door while logging every redirect hit to the
    # unified access.log so traffic scrolls as [levinix.com] on Honeybot's HUD.
    virtualHosts."levinix.com" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "levinix.com") ];
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/levinix.access.log ai_tracker;
      '';
      locations."/" = {
        return = "301 https://levinix.org$request_uri";
      };
    };

    # THE LEVINUX DECK (2026-10-21): Classic remark.js LPvg slideshow for
    # browsers, RFC 9110 raw Markdown (index.md) for Accept: text/markdown
    # agents.
    virtualHosts."levinux.com" = {
      forceSSL = true;
      enableACME = true;
      serverAliases = [ ("www." + "levinux.com") ];
      root = "/home/mike/www/levinux.com";
      extraConfig = ''
        access_log /var/log/nginx/access.log ai_tracker;
        access_log /var/log/nginx/levinux.access.log ai_tracker;
      '';

      locations."/" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          if ($serve_markdown) {
              rewrite ^(.*)/$ $1/index.md break;
              rewrite ^(.*[^/])$ $1/index.md break;
          }
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
    };

    virtualHosts."mikelev.in" = {
      default = true;       # Explicit default_server on :80 and :443 (beats alphabetical vhost order)
      forceSSL = true;      # Force all traffic to HTTPS 
      enableACME = true;    # Let's Encrypt magic 
      serverAliases = [ ("www." + "mikelev.in") ];

      # The Web Root
      root = "/home/mike/www/mikelev.in/_site"; 

      # 2. THE SWITCH: Route to the .md file if the sensor fired
      locations."/" = {

        # In virtualHosts."mikelev.in" locations."/" block
        extraConfig = ''
          add_header Vary "Accept" always;

          if ($new_uri) {
              return 301 $new_uri;
          }

          # THE ACTUAL SWITCH: rewrite to the sibling index.md when the
          # Accept-header sensor ($serve_markdown, from appendHttpConfig)
          # fired. Two rewrite forms cover both permalink shapes: a trailing
          # slash ("/some-post/") and a bare slug ("/some-post"), leaving
          # direct "/some-post/index.md" untouched so it never double-appends.
          if ($serve_markdown) {
              rewrite ^(.*)/$ $1/index.md break;
              rewrite ^(.*)/([^/.]+)$ $1/$2/index.md break;
          }

          # index.html BEFORE index.md: a normal (non-negotiated) request
          # always falls through to html. A negotiated request has already
          # been rewritten above so $uri hits the .md file on the first check.
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
      # THE JAVASCRIPT TRAPDOOR
      locations."= /api/telemetry/js_confirm.gif" = {
        extraConfig = "empty_gif;";
      };
      # THE 2ND BRAIN ARCHIVE: durable alias outside _site so jekyll build never wipes it
      locations."= /brain.zip" = {
        extraConfig = "alias /home/mike/www/qamy.ai/brain.zip;";
      };
      # SHARED OFF-GIT AUDIO STUDIO: durable alias outside _site with explicit MIME types
      locations."^~ /audio/" = {
        extraConfig = ''
          alias /home/mike/www/shared_audio/;
          types {
              audio/mpeg       mp3;
              application/json json;
          }
          default_type application/octet-stream;
        '';
      };
      # THE DISCORD DOOR: logs a first-party wire receipt before 302-redirecting to the Founding 1,000 invite
      locations."= /discord" = {
        return = "302 https://" + "discord" + ".gg/YVsBnxuHBt";
      };
      locations."= /discord/" = {
        return = "302 https://" + "discord" + ".gg/YVsBnxuHBt";
      };
      # THE YOUTUBE LIVE DOOR: non-cached 302 wire sensor (preserves ?src= & paid= in access.log)
      locations."= /live" = {
        extraConfig = ''
          add_header Cache-Control "no-store, no-cache, must-revalidate" always;
          return 302 https://www.youtube.com/MikeLevin/live;
        '';
      };
      locations."= /live/" = {
        extraConfig = ''
          add_header Cache-Control "no-store, no-cache, must-revalidate" always;
          return 302 https://www.youtube.com/MikeLevin/live;
        '';
      };
      # UTILITY PATRONAGE SWITCHBOARD (P0.99): keep crawler budget focused on articles
      locations."= /patronage" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          add_header X-Robots-Tag "noindex, nofollow" always;
          if ($serve_markdown) {
              rewrite ^ /patronage/index.md break;
          }
          try_files /patronage/index.html /patronage/index.md =404;
        '';
      };
      locations."^~ /patronage/" = {
        extraConfig = ''
          add_header Vary "Accept" always;
          add_header X-Robots-Tag "noindex, nofollow" always;
          if ($serve_markdown) {
              rewrite ^/patronage/?$ /patronage/index.md break;
          }
          try_files $uri $uri/index.html $uri/index.md =404;
        '';
      };
      # THE SOVEREIGN PATRONAGE & AGENTIC COMMERCE SWITCHBOARD (P0.94):
      locations."~ ^/tip(?:/(?<tip_sku>[A-Za-z0-9_-]+))?/?$" = {
        extraConfig = ''
          default_type "application/json; charset=utf-8";
          add_header Cache-Control "no-store, no-cache, must-revalidate" always;
          add_header Vary "Accept" always;
          add_header X-Robots-Tag "noindex, nofollow" always;
          add_header X-Patronage-SKU "$tip_sku_code" always;
          if ($tip_wants_json) {
              return 200 '{"protocol":"sunpug-agentic-patronage/v1","sku":"$tip_sku_code","item_id":"$tip_id","currency":"USD","default_amount":"$tip_amount_usd","human_approval_required":true,"checkout_url":"$tip_redirect_url"}';
          }
          return 302 "$tip_redirect_url";
        '';
      };
    };
  };

  # Define a user account. Don't forget to set a password with ‘passwd’.
  security.sudo.extraRules = [
    {
      users = [ "mike" ];
      commands = [
        {
          command = "/run/current-system/sw/bin/systemctl reload nginx";
          options = [ "NOPASSWD" ];
        }
        {
          command = "/run/current-system/sw/bin/systemctl reload-or-restart nginx";
          options = [ "NOPASSWD" ];
        }
      ];
    }
  ];

  users.users.mike = {
    isNormalUser = true;
    description = "Mike";
    extraGroups = [ "networkmanager" "wheel" "nginx" "video" "render" ];
    homeMode = "711"; 
    packages = with pkgs; [
    #  thunderbird
    ];
  };

  # Install firefox.
  programs.firefox.enable = true;

  # Allow unfree packages
  nixpkgs.config.allowUnfree = true;

  # List packages installed in system profile. To search, run:
  # $ nix search wget
  environment.systemPackages = with pkgs; [
    git
    ripgrep
    tmux
    sqlite
    alacritty
    kitty
    (python312.withPackages (ps: with ps; [
      rich
      pyfiglet
      textual
    ]))

    libva-utils
    intel-gpu-tools

    # The Broadcast Studio
    obs-studio
    pavucontrol     # Essential for routing audio (PulseAudio Volume Control)
    alsa-utils      # Essential for CLI audio playback (aplay)

    xfce.xfce4-session
    xfce.xfce4-terminal
    
    # The Automaton's Hands (Amiga AREXX style control)
    xdotool         # Keyboard/Mouse simulation
    wmctrl          # Window management

    # 🎭 THE PROPS (Visuals for the stage)
    cmatrix     # The "Digital Rain"
    fastfetch   # System info display (faster neofetch)
    bc          # Calculator (useful for timing math if needed)
    eza         # tree-command alternative that uses .gitignore as filter
    mpv         # Borderless video/GIF/image overlay player for MEDIA cues
    feh         # Lightweight X11 image viewer for MEDIA cues

    # 🗣️ THE VOICE (System Capability)
    piper-tts

    (writeShellScriptBin "stream" ''
      # --- Ensure 3-Voice Cast Models Exist (Norma/Shipmunk + Mike-E) ---
      MODEL_DIR="$HOME/.local/share/piper_voices"
      MODEL_NAME="en_US-amy-low.onnx"
      JSON_NAME="en_US-amy-low.onnx.json"
      URL_BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/low"
      MIKE_MODEL_NAME="en_US-ryan-low.onnx"
      MIKE_JSON_NAME="en_US-ryan-low.onnx.json"
      MIKE_URL_BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/low"

      mkdir -p "$MODEL_DIR"
      if [ ! -s "$MODEL_DIR/$MODEL_NAME" ] || [ ! -s "$MODEL_DIR/$JSON_NAME" ]; then
        echo "📥 Downloading Norma/Shipmunk voice model ($MODEL_NAME)..."
        ${pkgs.curl}/bin/curl -fsSL -o "$MODEL_DIR/$MODEL_NAME" "$URL_BASE/$MODEL_NAME?download=true"
        ${pkgs.curl}/bin/curl -fsSL -o "$MODEL_DIR/$JSON_NAME" "$URL_BASE/$JSON_NAME?download=true"
      fi
      if [ ! -s "$MODEL_DIR/$MIKE_MODEL_NAME" ] || [ ! -s "$MODEL_DIR/$MIKE_JSON_NAME" ]; then
        echo "📥 Downloading Mike-E voice model ($MIKE_MODEL_NAME)..."
        ${pkgs.curl}/bin/curl -fsSL -o "$MODEL_DIR/$MIKE_MODEL_NAME" "$MIKE_URL_BASE/$MIKE_MODEL_NAME?download=true"
        ${pkgs.curl}/bin/curl -fsSL -o "$MODEL_DIR/$MIKE_JSON_NAME" "$MIKE_URL_BASE/$MIKE_JSON_NAME?download=true"
      fi
      # ---------------------------------

      while true; do
        echo "🛡️ Watchdog: Launching Stream..."
        
        # We use nix develop to enter the environment defined in the flake
        # and run our new python orchestrator
        nix develop /home/mike/www/mikelev.in#quiet --command python3 -u /home/mike/www/mikelev.in/scripts/stream.py
        
        echo "🛑 Process died. Rebooting in 5s..."
        sleep 5
      done
    '')

    (writeShellScriptBin "stream-stage" ''
      uid="$(id -u)"
      export DISPLAY="''${DISPLAY:-:10.0}"
      export XAUTHORITY="''${XAUTHORITY:-$HOME/.Xauthority}"
      export XDG_RUNTIME_DIR="''${XDG_RUNTIME_DIR:-/run/user/$uid}"
      if [ -z "''${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "$XDG_RUNTIME_DIR/bus" ]; then
        export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
      fi
      exec ${pkgs.kitty}/bin/kitty \
        --config "${honeybotKittyConf}" \
        --class "honeybot-stage" \
        --title "HONEYBOT A.I. FISHTANK" \
        --start-as=fullscreen \
        stream "$@"
    '')

    (writeShellScriptBin "window" ''
      duration="30"
      if [ "$#" -gt 0 ] && [[ "$1" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
        duration="$1"
        shift
      fi
      if [ "$#" -eq 0 ]; then
        echo "Usage: window [duration] command [args...]"
        exit 1
      fi

      DISPLAY="''${DISPLAY:-:10.0}" python3 - "$duration" "$@" <<'PY'
import sys
sys.path.insert(0, "/home/mike/www/mikelev.in")
from imports.ascii_displays import conjure_window
conjure_window(sys.argv[2:], duration=float(sys.argv[1]))
PY
    '')

    # 🎬 THE PERFORMER (The Choreographed Scene)
    (writeShellScriptBin "perform" ''
      # --- Setup ---
      MODEL_DIR="$HOME/.local/share/piper_voices"
      MODEL_NAME="en_US-amy-low.onnx"
      CACHE_DIR="/tmp/honeybot_voice_cache"
      mkdir -p "$CACHE_DIR"

      # ---------------------------------------------------------
      # THE ENGINE: Voice-Driven Timing
      # ---------------------------------------------------------
      
      # 1. Pre-render (Same as before)
      prepare() {
        local key="$1"
        local text="$2"
        echo "⚙️  Pre-rendering [$key]..."
        echo "$text" | \
          ${pkgs.piper-tts}/bin/piper --model "$MODEL_DIR/$MODEL_NAME" --output_raw > "$CACHE_DIR/$key.raw"
      }


      # 2. Action: Visual Background, Audio Foreground
      action() {
        local key="$1"
        local visual_cmd="$2"
        
        echo "---------------------------------------------------"
        echo "🎬 SCENE START: [$key]"
        
        # Start Visual in Background
        # We run it directly if possible to avoid subshell nesting hell
        # But eval is needed for complex strings
        bash -c "$visual_cmd" &
        VISUAL_PID=$!
        
        # Give it a moment to paint
        sleep 0.2
        
        # Play Audio (Blocking - The Timer)
        ${pkgs.alsa-utils}/bin/aplay -r 22050 -f S16_LE -t raw "$CACHE_DIR/$key.raw" 2>/dev/null
        
        # Scene Over. KILL THE CHILDREN.
        # This kills any process whose Parent Process ID (PPID) is our background shell
        pkill -P $VISUAL_PID
        
        # Then kill the shell itself
        kill $VISUAL_PID 2>/dev/null
        wait $VISUAL_PID 2>/dev/null
        
        # Restore terminal sanity (cmatrix often breaks newlines)
        stty sane
        
        echo "---------------------------------------------------"
      }

      # ---------------------------------------------------------
      # THE SCRIPT (Pre-production)
      # ---------------------------------------------------------
      echo "📝 Scripting the scene..."
      prepare "intro"   "Initiating visual diagnostic sequence. Stand by."
      prepare "matrix"  "Injecting digital rain into the framebuffer. Observe the flow."
      prepare "stats"   "Matrix simulation stable. Querying hardware abstraction layer."
      prepare "outro"   "Diagnostic complete. System nominal. Returning control to Watchdog."

      # ---------------------------------------------------------
      # THE PERFORMANCE (Execution)
      # ---------------------------------------------------------
      
      # Scene 1: Intro (Just voice)
      # We sleep in background to keep the PID logic valid
      action "intro" "sleep 10" 

      # Scene 2: The Matrix
      # REMOVED timeout command. The voice is the timeout.
      action "matrix" "${pkgs.cmatrix}/bin/cmatrix -b"

      # Scene 3: Stats
      # fastfetch finishes fast, so audio will continue over the static output
      action "stats" "${pkgs.fastfetch}/bin/fastfetch --logo none"

      # Scene 4: Outro
      action "outro" "sleep 10"
      
      # Cleanup
      rm -rf "$CACHE_DIR"
    '')

    # 🛡️ THE WATCHDOG (The Director)
    # Updated to call 'perform' instead of 'hello-voice'
    (writeShellScriptBin "hello" ''
      # 1. Define Model Storage
      MODEL_DIR="$HOME/.local/share/piper_voices"
      mkdir -p "$MODEL_DIR"
      
      MODEL_NAME="en_US-amy-low.onnx"
      JSON_NAME="en_US-amy-low.onnx.json"
      URL_BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/low"
      MIKE_MODEL_NAME="en_US-ryan-low.onnx"
      MIKE_JSON_NAME="en_US-ryan-low.onnx.json"
      MIKE_URL_BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/low"
      
      # 2. Fetch if missing
      if [ ! -s "$MODEL_DIR/$MODEL_NAME" ] || [ ! -s "$MODEL_DIR/$JSON_NAME" ]; then
        echo "📥 Downloading Norma/Shipmunk voice model (One-time setup)..."
        ${pkgs.curl}/bin/curl -fsSL -o "$MODEL_DIR/$MODEL_NAME" "$URL_BASE/$MODEL_NAME?download=true"
        ${pkgs.curl}/bin/curl -fsSL -o "$MODEL_DIR/$JSON_NAME" "$URL_BASE/$JSON_NAME?download=true"
      fi
      if [ ! -s "$MODEL_DIR/$MIKE_MODEL_NAME" ] || [ ! -s "$MODEL_DIR/$MIKE_JSON_NAME" ]; then
        echo "📥 Downloading Mike-E voice model (One-time setup)..."
        ${pkgs.curl}/bin/curl -fsSL -o "$MODEL_DIR/$MIKE_MODEL_NAME" "$MIKE_URL_BASE/$MIKE_MODEL_NAME?download=true"
        ${pkgs.curl}/bin/curl -fsSL -o "$MODEL_DIR/$MIKE_JSON_NAME" "$MIKE_URL_BASE/$MIKE_JSON_NAME?download=true"
      fi

      echo "🛡️ Watchdog Active. Starting Performance Loop..."
      
      # 3. The Infinite Loop
      while true; do
        echo "🎬 Action!"
        
        # Run the Choreographed Scene
        perform
        
        # The Intermission
        echo "⏳ Intermission (30 seconds)..."
        sleep 30
      done
    '')
  ];

  # The "Studio" Aliases
  # 'showips' = Old Aquarium (Legacy)
  # 'logs' = New Logs (The Pulse)
    environment.shellAliases = {
    showips = "tail -f /var/log/nginx/access.log | nix develop /home/mike/www/mikelev.in#quiet --command python3 -u /home/mike/www/mikelev.in/scripts/showips.py";
    logs = "tail -f /var/log/nginx/access.log | nix develop /home/mike/www/mikelev.in#quiet --command python3 -u /home/mike/www/mikelev.in/scripts/logs.py";
    patronus = "DISPLAY=:10.0 python3 -c \"import sys; sys.path.insert(0, '/home/mike/www/mikelev.in'); from imports.ascii_displays import patronus; target=sys.argv[1] if len(sys.argv) > 1 else 'white_rabbit'; patronus(target)\"";
  };

  # 1. The Editor (The Bridge to AI)
  programs.neovim = {
    enable = true;
    defaultEditor = true;
    viAlias = true;
    vimAlias = true;
  };

  # Some programs need SUID wrappers, can be configured further or are
  # started in user sessions.
  # programs.mtr.enable = true;
  # programs.gnupg.agent = {
  #   enable = true;
  #   enableSSHSupport = true;
  # };

  # List services that you want to enable:

  # Enable the OpenSSH daemon.
  # services.openssh.enable = true;

  # Open ports in the firewall.
  # networking.firewall.allowedTCPPorts = [ ... ];
  # networking.firewall.allowedUDPPorts = [ ... ];
  # Or disable the firewall altogether.
  # networking.firewall.enable = false;

  # === Declarative Namecheap DDNS Heartbeat ===
  # Teaches systemd to run, on a timer, the exact three-parameter Namecheap
  # update request proven by hand (ErrCount 0). The token is read at RUNTIME via
  # $(cat ...) inside ExecStart, so only the command structure is evaluated into
  # the Nix store -- the secret string never lands there. curl uses -sS (not -s)
  # so a non-zero ErrCount surfaces in journalctl instead of failing silently.
  systemd.services.namecheap-ddns = {
    description = "Update Namecheap Dynamic DNS Apex Record";
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    serviceConfig = {
      Type = "oneshot";
      User = "root";
      ExecStart = "${pkgs.bash}/bin/bash -c '${pkgs.curl}/bin/curl -sS \"https://dynamicdns.park-your-domain.com/update?host=@&domain=mikelev.in&password=$(${pkgs.coreutils}/bin/cat /etc/nixos/secrets/namecheap-ddns.token)\"'";
    };
  };

  systemd.timers.namecheap-ddns = {
    description = "Trigger Namecheap DDNS update every 15 minutes";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnBootSec = "2min";
      OnUnitActiveSec = "15min";
    };
  };

  # This value determines the NixOS release from which the default
  # settings for stateful data, like file locations and database versions
  # on your system were taken. It‘s perfectly fine and recommended to leave
  # this value at the release version of the first install of this system.
  # Before changing this value read the documentation for this option
  # (e.g. man configuration.nix or on https://nixos.org/nixos/options.html).
  system.stateVersion = "25.05"; # Did you read the comment?

}
