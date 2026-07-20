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

      # Dev-only: record every *.tape with VHS, then mark the margin colour
      # transparent so the GIFs blend with any page background.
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

          for tape in "''${tapes[@]}"; do
            echo "record-tapes: vhs $tape" >&2
            vhs "$tape"
          done


          # Are transparent & rounded corners for the vhs gifs worth it? No... Do we have them anyway in slop form? Yes.


          # Make the VHS margin transparent without re-encoding frame data.
          # Finds the margin palette entry via pixel (0,0), swaps it to #123456,
          # then sets transparent=that index on frame 0 only, leaving delta
          # frames' own transparent=255 (#00FF00 VHS skip colour) intact.
          mask_gif() {
            local gif="$1"
            local tmp py
            tmp="$(mktemp --suffix=.gif)"
            py="$(mktemp --suffix=.py)"
            cat > "$py" << PYEOF
import sys, subprocess
src, dst = sys.argv[1], sys.argv[2]
with open(src, "rb") as f:
    data = bytearray(f.read())
corner = subprocess.check_output(
    ["ffmpeg", "-y", "-i", src, "-vframes", "1",
     "-filter_complex", "crop=1:1:0:0,format=rgb24",
     "-f", "rawvideo", "-"],
    stderr=subprocess.DEVNULL)[:3]
r, g, b = corner
packed = data[10]
has_gct = bool(packed >> 7)
n = 2 ** ((packed & 7) + 1)
idx = next((i for i in range(n) if data[13+i*3:13+i*3+3] == bytes([r, g, b])), None)
if idx is None:
    raise RuntimeError(f"Corner #{r:02X}{g:02X}{b:02X} not found in palette")
data[13+idx*3:13+idx*3+3] = b"\x12\x34\x56"
pos = 13 + (n * 3 if has_gct else 0)
while pos < len(data):
    bl = data[pos]
    if bl == 0x21:
        if data[pos+1] == 0xF9:
            data[pos+3] |= 0x01
            data[pos+6] = idx
            break
        pos += 2
        while True:
            sz = data[pos]; pos += 1
            if sz == 0: break
            pos += sz
    elif bl == 0x2C:
        gce = bytearray([0x21, 0xF9, 0x04, 0x01, 0x04, 0x00, idx, 0x00])
        data[pos:pos] = gce
        break
    else:
        break
with open(dst, "wb") as f:
    f.write(data)
PYEOF
            python3 "$py" "$gif" "$tmp"
            rm -f "$py"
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
            echo "record-tapes: mask $gif" >&2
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
