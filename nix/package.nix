{ lib, python3Packages }:

python3Packages.buildPythonApplication {
  pname = "aarbot";
  version = "0.1.0";
  pyproject = true;

  # Only Python sources, so secrets and databases never reach the Nix store.
  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../pyproject.toml
      ../pytest.ini
      (lib.fileset.fileFilter (file: file.hasExt "py") ../aarbot)
      (lib.fileset.fileFilter (file: file.hasExt "py") ../tests)
    ];
  };

  build-system = [ python3Packages.setuptools ];

  dependencies = with python3Packages; [
    aiohttp
    discordpy
    python-dotenv
  ];

  nativeCheckInputs = with python3Packages; [
    pytest-asyncio
    pytestCheckHook
  ];

  pythonImportsCheck = [ "aarbot" ];

  meta = {
    description = "Discord bot collecting Arma 3 After Action Reviews";
    mainProgram = "aarbot";
    platforms = lib.platforms.linux;
  };
}
