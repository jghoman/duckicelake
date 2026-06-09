# runner/

Python deps for the test runner container, managed with `uv`.

To regenerate the lockfile (run from the host with `uv` installed, or
inside the runner with `just shell`):

```sh
cd integration/runner
uv lock
```

The runner image is built from `../docker/runner.Dockerfile` and reads
this `pyproject.toml` during build.
