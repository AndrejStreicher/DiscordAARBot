{
  description = "Discord bot collecting Arma 3 After Action Reviews";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";

  outputs = { self, nixpkgs }:
    let
      forAllSystems = f:
        nixpkgs.lib.genAttrs [ "x86_64-linux" "aarch64-linux" ]
          (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAllSystems (pkgs: rec {
        aarbot = pkgs.callPackage ./nix/package.nix { };
        default = aarbot;
      });

      nixosModules = rec {
        aarbot = ./nix/module.nix;
        default = aarbot;
      };

      # `nix flake check` builds the package, which runs the tests.
      checks = forAllSystems (pkgs: {
        package = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
      });
    };
}
