{
  description = "Kissytape — local 2-player TUI run game";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in {
      # Build native hot path:
      #   python3 -m venv .venv && source .venv/bin/activate
      #   nix develop -c bash -lc 'cd engine && maturin develop --release'
      # buildInputs: python for PyO3 linking during maturin develop
      devShells.${system}.default = pkgs.mkShell {
        packages = [
          pkgs.python3
          pkgs.rustc
          pkgs.cargo
          pkgs.maturin
          pkgs.pkg-config
          pkgs.python3Packages.pynacl
        ];
        buildInputs = [ pkgs.python3 ];
      };
    };
}
