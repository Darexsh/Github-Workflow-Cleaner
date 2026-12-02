<div align="center">
  <img src="assets/workflow-cleaner-banner.svg" alt="GitHub Workflow Cleaner — review, filter, and clean up workflow run history" width="100%">

  <p><strong>A small desktop tool for keeping GitHub Actions run history under control.</strong></p>

  <p>
    <img src="https://img.shields.io/badge/Python-3-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3">
    <img src="https://img.shields.io/badge/interface-Tkinter-0F766E?style=for-the-badge" alt="Tkinter interface">
    <img src="https://img.shields.io/badge/requires-GitHub_CLI-24292F?style=for-the-badge&logo=github&logoColor=white" alt="Requires GitHub CLI">
  </p>
</div>

## What it does

Browse repositories available to your GitHub account, load their workflow runs, preview a deletion filter, and remove matching completed runs from a simple desktop interface.

| Pick a target | Shape the cleanup | Stay in control |
| --- | --- | --- |
| Browse by owner and search repositories. | Choose a workflow and filter by result, age, or number to keep. | Review the deletion count, watch progress, and cancel between requests. |

The dashboard also shows run totals and keeps an activity log you can copy or clear.

> [!WARNING]
> Deleting a workflow run is permanent. GitHub also removes that run's logs and artifacts. Check **To delete** and the confirmation dialog before continuing. Active runs are excluded.

## Quick start

### Requirements

- Python 3 with Tkinter available.
- [GitHub CLI](https://cli.github.com/) installed and available as `gh` to use GitHub features. The window can still open without it.
- A GitHub account with access to the repositories you want to manage and permission to delete their workflow runs.
- An internet connection.

The app uses Python's standard library; there are no `pip` packages to install.

### Run the app

The app runs on Windows and Linux when Python and Tkinter are available. From this directory, launch it with:

```bash
python3 Github-Workflow-Cleaner.pyw
```

On Windows, open the `.pyw` file directly or run `pythonw Github-Workflow-Cleaner.pyw` to avoid a console window. On Linux, install your distribution's Tkinter package if `tkinter` is missing.

If the GitHub CLI is missing, the app still starts and offers to open its download page. If `gh` is installed but not authenticated, the app offers browser-based device login. After connecting, choose an owner and repository, load the runs, and set your filters.

## Cleanup filters

The workflow selector can narrow any filter to one workflow. The app only includes completed runs in the deletion preview.

| Filter | Runs selected for deletion |
| --- | --- |
| **All runs** | Every completed run for the selected repository and workflow. |
| **Failed runs** | Completed runs whose conclusion is failure. |
| **Successful runs** | Completed runs whose conclusion is success. |
| **Older than X days** | Completed runs created before the selected age. |
| **Keep latest X runs** | Completed runs after the newest X runs in the selected scope. |

Before deletion, the app displays the repository, workflow, filter, and number of runs that will be removed. During a cleanup, **Cancel** stops the operation after the current GitHub request finishes.

## Account and privacy

Authentication is handled by GitHub CLI. The app uses that local CLI login to make GitHub API requests; it does not ask you to paste a token into the app. **Logout** removes the selected account from the local GitHub CLI configuration on this computer. It does not revoke the token on GitHub.

## Project files

- `Github-Workflow-Cleaner.pyw` — desktop application.
- `assets/workflow-cleaner-banner.svg` — README banner artwork.

## License

This project is licensed under the [MIT License](LICENSE).
