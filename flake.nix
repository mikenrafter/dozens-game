{
  description = "Dozens — local 2-player TUI run game";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};

      pythonEnv = pkgs.python3.withPackages (ps: [ ps.pynacl ]);

      # Resolve package root: explicit DOZENS_ROOT, else git checkout, else flake source.
      rootResolve = ''
        if [[ -n "''${DOZENS_ROOT:-}" ]]; then
          root="$DOZENS_ROOT"
        elif root=$(git rev-parse --show-toplevel 2>/dev/null) \
          && [[ -f "$root/main.py" && -f "$root/paths.py" ]]; then
          :
        else
          root="${self}"
        fi
        export PYTHONPATH="$root''${PYTHONPATH:+:$PYTHONPATH}"
        if [[ -d "$root/.venv" ]]; then
          for sp in "$root"/.venv/lib/python*/site-packages; do
            if [[ -d "$sp" ]]; then
              export PYTHONPATH="$sp:$PYTHONPATH"
            fi
          done
        fi
      '';

      dozens = pkgs.writeShellApplication {
        name = "dozens";
        runtimeInputs = [ pythonEnv pkgs.git ];
        text = ''
          ${rootResolve}
          exec python3 "$root/main.py" "$@"
        '';
      };

      # Dev-only: require a writable checkout (never the Nix store).
      mkSearchTool = name: script: pkgs.writeShellApplication {
        name = name;
        runtimeInputs = [ pythonEnv pkgs.git ];
        text = ''
          if [[ -n "''${DOZENS_ROOT:-}" && -f "''${DOZENS_ROOT}/main.py" ]]; then
            root="$DOZENS_ROOT"
          elif root=$(git rev-parse --show-toplevel 2>/dev/null) \
            && [[ -f "$root/main.py" && -f "$root/paths.py" ]]; then
            :
          else
            echo "${name}: run from the dozens-game checkout (e.g. nix develop)" >&2
            exit 1
          fi
          case "$root" in
            /nix/store/*)
              echo "${name}: refusing to write into the Nix store; use nix develop" >&2
              exit 1
              ;;
          esac
          export DOZENS_ROOT="$root"
          export PYTHONPATH="$root''${PYTHONPATH:+:$PYTHONPATH}"
          if [[ -d "$root/.venv" ]]; then
            for sp in "$root"/.venv/lib/python*/site-packages; do
              if [[ -d "$sp" ]]; then
                export PYTHONPATH="$sp:$PYTHONPATH"
              fi
            done
          fi
          exec python3 "$root/${script}" "$@"
        '';
      };

      searchPuzzles = mkSearchTool "search-puzzles" "probe_day.py";
      searchBalance = mkSearchTool "search-balance" "balance_cascade.py";

      # Dev-only: record every *.tape with VHS, then alpha-mask GIFs to match
      # tape chrome (Margin 5 + BorderRadius 10 → transparent outside).
      recordTapes = pkgs.writeShellApplication {
        name = "record-tapes";
        runtimeInputs = [
          pkgs.vhs
          pkgs.ffmpeg
          pkgs.ttyd
          pkgs.git
          dozens
        ];
        text = ''
          if [[ -n "''${DOZENS_ROOT:-}" && -f "''${DOZENS_ROOT}/main.py" ]]; then
            root="$DOZENS_ROOT"
          elif root=$(git rev-parse --show-toplevel 2>/dev/null) \
            && [[ -f "$root/main.py" && -f "$root/paths.py" ]]; then
            :
          else
            echo "record-tapes: run from the dozens-game checkout (e.g. nix develop)" >&2
            exit 1
          fi
          case "$root" in
            /nix/store/*)
              echo "record-tapes: refusing to write into the Nix store; use nix develop" >&2
              exit 1
              ;;
          esac
          cd "$root"

          shopt -s nullglob
          tapes=(*.tape)
          if (( ''${#tapes[@]} == 0 )); then
            echo "record-tapes: no *.tape files in $root" >&2
            exit 1
          fi

          # Match Set Margin / Set BorderRadius in the tapes.
          margin=5
          radius=10

          for tape in "''${tapes[@]}"; do
            echo "record-tapes: vhs $tape" >&2
            vhs "$tape"
          done

          # Transparent outside a rounded rect inset by $margin with corner
          # radius $radius (same chrome VHS draws via Margin + BorderRadius).
          mask_gif() {
            local gif="$1"
            local tmp fc
            tmp="$(mktemp --suffix=.gif)"
            fc="$(mktemp --suffix=.fc)"
            cat >"$fc" <<EOF
[0:v]format=yuva444p,geq=lum='p(X,Y)':a='if(lt(X\,$margin)+gt(X\,W-1-$margin)+lt(Y\,$margin)+gt(Y\,H-1-$margin)\,0\,if(gt(abs((W-2*$margin)/2-(X-$margin))\,(W-2*$margin)/2-$radius)*gt(abs((H-2*$margin)/2-(Y-$margin))\,(H-2*$margin)/2-$radius)\,if(lte(hypot($radius-((W-2*$margin)/2-abs((W-2*$margin)/2-(X-$margin)))\,$radius-((H-2*$margin)/2-abs((H-2*$margin)/2-(Y-$margin))))\,$radius)\,255\,0)\,255))',split[s0][s1];[s0]palettegen=reserve_transparent=1[p];[s1][p]paletteuse=alpha_threshold=128
EOF
            ffmpeg -y -i "$gif" -/filter_complex "$fc" "$tmp"
            rm -f "$fc"
            mv -f "$tmp" "$gif"
          }

          for tape in "''${tapes[@]}"; do
            gif="$(awk '/^Output[[:space:]]+/ { print $2; exit }' "$tape")"
            if [[ -z "$gif" ]]; then
              echo "record-tapes: $tape has no Output directive" >&2
              exit 1
            fi
            if [[ ! -f "$gif" ]]; then
              echo "record-tapes: expected GIF missing after vhs: $gif" >&2
              exit 1
            fi
            echo "record-tapes: mask $gif (margin=''${margin}px radius=''${radius}px)" >&2
            mask_gif "$gif"
          done
        '';
      };
    in {
      packages.${system} = {
        inherit dozens;
        default = dozens;
        # Flake outputs for discovery; installed on PATH only in the devshell.
        search-puzzles = searchPuzzles;
        search-balance = searchBalance;
        record-tapes = recordTapes;
      };

      apps.${system}.default = {
        type = "app";
        program = "${dozens}/bin/dozens";
      };

      # Build native hot path:
      #   python3 -m venv .venv && source .venv/bin/activate
      #   nix develop -c bash -lc 'cd engine && maturin develop --release'
      # buildInputs: python for PyO3 linking during maturin develop
      devShells.${system}.default = pkgs.mkShell {
        packages = [
          pythonEnv
          pkgs.rustc
          pkgs.cargo
          pkgs.maturin
          pkgs.pkg-config
          pkgs.git
          pkgs.vhs
          pkgs.ffmpeg
          pkgs.ttyd
          dozens
          searchPuzzles
          searchBalance
          recordTapes
        ];
        buildInputs = [ pkgs.python3 ];
        shellHook = ''
          if root=$(git rev-parse --show-toplevel 2>/dev/null) \
            && [[ -f "$root/main.py" ]]; then
            export DOZENS_ROOT="$root"
          fi
        '';
      };
    };
}
