As a developer, when I search the plugin for `doubles_question` or another name removed here, I expect no result, and then I expect hub to work as it did before.

```mermaid
flowchart LR
  removed[Removed, 967 lines] --> library["Library<br/>4 unused functions"]
  removed --> parts["Parts<br/>1 constant, 1 import"]
  removed --> texts["Texts<br/>17 files no chat ever loaded"]
  removed --> tests["Tests<br/>old lab tests, helpers and fixtures"]
```

*What went, by area of the repo.*

<details><summary>What stays, although it looks unused</summary>

- hubctl's old move code. Installs from before 0.20.1 still need it to upgrade.
- `tests/lab/mock_api.py`. The script that records hub's demo clips uses it.

</details>
