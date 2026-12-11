# First-run acceptance checks

Use a disposable profile or a clean test account and a test project.

1. Build the update package and both EXEs. Check their contents and SHA-256 hashes.
2. Install Online with an empty private runtime cache. Separately install Offline without a network connection. Confirm that the native `ExpertIDLE.exe` starts.
3. Complete first-run setup, run the sample with F5, and execute a command in the Python console. Run a command in the terminal and exit the shell.
4. Record a Time Travel session. Step through frames, open details, and check cancellation, reduced motion, and keyboard focus.
5. Edit a file without saving, then close with drafts. Reopen the app and check the restored text, active tab, and file on disk.
6. Apply an update to an existing installation, then roll back. Verify that Setup reuses the installation and preserves the profile, projects, and drafts.

See the [acceptance matrix](ACCEPTANCE.md) for commands and the scope of each check.
