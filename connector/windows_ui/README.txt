XFMEA Connector | Windows test workspace

Automated tests
  Extract the entire ZIP to a new local folder. Double-click Run Unit Tests.cmd.
  Only 64-bit Windows and x64 Python 3.12 with venv and pip are required.
  The launcher installs the bundled test dependencies into .venv, including
  a private Java runtime. No system Java installation or network is needed.
  Keep both sample databases closed. Tests use temporary copies and simulate
  Windows RSDB sessions. The console shows each result and stays open.
  Expect 85 tests and OK. Skips count as an incomplete run.
  For a live ReliaSoft test, use Start XFMEA.cmd and Run checks as described below.

Requirements for the live checks
  64-bit Windows with x64 Python 3.12, including venv and pip
  Installed and licensed ReliaSoft 2023, with access to the test project
  Your workplace policy must permit the 32-bit Windows PowerShell worker

Start
  1. Extract the entire ZIP to a short, writable local folder such as C:\XFTest.
  2. Close the test database in XFMEA. Double-click Start XFMEA.cmd.
  3. If prompted, paste the full path of the trusted ReliaSoft 2023 installation
     folder containing RSDB.DLL and RSOfficeDataStructures.DLL.
  4. Leave the console open. The default browser opens the local Streamlit app.
     If needed, open the local URL printed in the console.
  5. Click Run checks. Expand the results for details. Stop with Ctrl+C.

The launcher uses XFMEA_API_DIR first, then the standard Program Files folders
when unset. A folder you enter applies only to this launch. To choose a different
installation, set XFMEA_API_DIR in the launching shell. The bundled wheels install
into .venv in the extracted folder without a package server or administrator access.
Python and ReliaSoft are separate prerequisites. No ReliaSoft DLLs are bundled.

Expected sample
  Project 1 of RSDatabase1-Phase3.rsr23 contains 14 records. Under Vehicle,
  Powertrain and Coolant Pump, follow the function to Seized shaft. Its occurrence
  is 3 and detection is 4. Windows RSDB should appear at the top. The six checks
  should pass, including transaction rollback and reading the committed copy.
  The checks use temporary copies that are removed when the checks finish.

Use Open database for a different closed, local Standard FMEA test copy.
Use List accessible projects to see project IDs and edit permissions.
This experimental connector is for standalone .rsr23 test files only.
Do not use shared or production repositories. Keep the UI on localhost.

Troubleshooting
  Check the Python version with py -3.12 --version. If pip reports a missing
  package, verify that the archive was fully extracted and Python is x64.
  The selected file must be closed and readable. Write tests need edit permission.
  A blocked PowerShell worker requires help from your administrator. Follow local
  script policy. If there is a failure, keep the first failed step and its details.
  Passing the automated checks does not verify every XFMEA display or risk rule.
