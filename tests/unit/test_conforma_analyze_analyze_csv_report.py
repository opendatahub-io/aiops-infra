"""Tests for conforma-analyze analyze_csv_report.py."""

from __future__ import annotations

from datetime import datetime, timezone
from dataclasses import replace
from collections import Counter
import json
import runpy

import pytest
import yaml

import analyze_csv_report
import conforma_context_ops


@pytest.fixture
def sample_records():
    """Create a list of ViolationRecords for testing."""
    return [
        analyze_csv_report.ViolationRecord(
            type="violation",
            component_name="comp-a",
            image="img:sha",
            message='Task "prefetch-dependencies" is not trusted',
            effective_on="2026-01-01",
            code="trusted_task.trusted",
            title="Task must be trusted",
            description="desc",
            solution="Upgrade task",
            release="rhoai-3.4",
        ),
        analyze_csv_report.ViolationRecord(
            type="violation",
            component_name="comp-a",
            image="img:sha",
            message="Task is not hermetic",
            effective_on="2026-01-01",
            code="hermetic_task.hermetic",
            title="Hermetic build required",
            description="desc",
            solution="Enable hermetic builds",
            release="rhoai-3.4",
        ),
        analyze_csv_report.ViolationRecord(
            type="violation",
            component_name="comp-b",
            image="img:sha",
            message="RPM not signed with key 1234567890abcdef",
            effective_on="2026-02-01",
            code="rpm_signature.allowed",
            title="RPM signing required",
            description="desc",
            solution="Sign RPMs",
            release="rhoai-3.4",
        ),
        analyze_csv_report.ViolationRecord(
            type="violation",
            component_name="comp-c",
            image="img:sha",
            message='Task "prefetch-dependencies" is not trusted',
            effective_on="2026-01-01",
            code="trusted_task.trusted",
            title="Task must be trusted",
            description="desc",
            solution="Upgrade task",
            release="rhoai-3.4",
        ),
    ]


class TestLoadCsv:
    def test_filters_violations_only(self, tmp_csv):
        records = analyze_csv_report.load_csv(tmp_csv)
        assert len(records) == 3
        assert all(r.type == "violation" for r in records)

    def test_sets_release_from_stem(self, tmp_csv):
        records = analyze_csv_report.load_csv(tmp_csv)
        assert all(r.release == "rhoai-3.4" for r in records)

    def test_explicit_release(self, tmp_csv):
        records = analyze_csv_report.load_csv(tmp_csv, release="custom-release")
        assert all(r.release == "custom-release" for r in records)


class TestLoadReportsDir:
    def test_loads_all_csvs(self, tmp_reports_dir):
        records = analyze_csv_report.load_reports_dir(tmp_reports_dir)
        assert len(records) == 3

    def test_empty_dir(self, tmp_path):
        records = analyze_csv_report.load_reports_dir(tmp_path)
        assert records == []


class TestExtractUntrustedTasks:
    def test_extracts_task_names(self, sample_records):
        tasks = analyze_csv_report.extract_untrusted_tasks(sample_records)
        assert "prefetch-dependencies" in tasks
        assert tasks["prefetch-dependencies"] == 2

    def test_no_trusted_task_violations(self):
        records = [
            analyze_csv_report.ViolationRecord(
                type="violation",
                component_name="comp",
                image="img",
                message="not hermetic",
                effective_on="2026-01-01",
                code="hermetic_task.hermetic",
                title="t",
                description="d",
                solution="s",
            ),
        ]
        tasks = analyze_csv_report.extract_untrusted_tasks(records)
        assert tasks == {}

    def test_ignores_trusted_messages_without_task_name(self):
        record = analyze_csv_report.ViolationRecord(
            type="violation",
            component_name="comp",
            image="img",
            message="not trusted",
            effective_on="",
            code="trusted_task.trusted",
            title="t",
            description="d",
            solution="s",
        )
        assert analyze_csv_report.extract_untrusted_tasks([record]) == {}


class TestExtractRpmSignatureDetails:
    def test_extracts_details(self, sample_records):
        details = analyze_csv_report.extract_rpm_signature_details(sample_records)
        assert len(details) == 1
        assert details[0]["component"] == "comp-b"

    def test_deduplicates(self):
        records = [
            analyze_csv_report.ViolationRecord(
                type="violation",
                component_name="comp-a",
                image="img",
                message="key 1234",
                effective_on="",
                code="rpm_signature.allowed",
                title="t",
                description="d",
                solution="s",
            ),
            analyze_csv_report.ViolationRecord(
                type="violation",
                component_name="comp-a",
                image="img",
                message="key 1234",
                effective_on="",
                code="rpm_signature.allowed",
                title="t",
                description="d",
                solution="s",
            ),
        ]
        details = analyze_csv_report.extract_rpm_signature_details(records)
        assert len(details) == 1


class TestComputeComponentPatterns:
    def test_identifies_patterns(self, sample_records):
        patterns = analyze_csv_report.compute_component_patterns(sample_records)
        assert len(patterns) > 0
        all_components = []
        for p in patterns:
            all_components.extend(p["components"])
        assert "comp-a" in all_components

    def test_groups_same_code_combos(self):
        records = [
            analyze_csv_report.ViolationRecord(
                type="violation",
                component_name="comp-a",
                image="img",
                message="msg",
                effective_on="",
                code="code.one",
                title="t",
                description="d",
                solution="s",
            ),
            analyze_csv_report.ViolationRecord(
                type="violation",
                component_name="comp-b",
                image="img",
                message="msg",
                effective_on="",
                code="code.one",
                title="t",
                description="d",
                solution="s",
            ),
        ]
        patterns = analyze_csv_report.compute_component_patterns(records)
        assert len(patterns) == 1
        assert patterns[0]["count"] == 2


class TestComputeEffectiveDates:
    def test_counts_by_date(self, sample_records):
        dates = analyze_csv_report.compute_effective_dates(sample_records)
        assert "2026-01-01" in dates
        assert dates["2026-01-01"] == 3
        assert "2026-02-01" in dates


class TestAnalyze:
    def test_full_analysis(self, sample_records):
        result = analyze_csv_report.analyze(sample_records)
        assert result.total_violations == 4
        assert result.unique_codes == 3
        assert result.unique_components == 3
        assert len(result.violations_by_code) == 3
        assert len(result.violations_by_component) == 3

    def test_recommendations_generated(self, sample_records):
        result = analyze_csv_report.analyze(sample_records)
        assert len(result.priority_recommendations) > 0
        actions = {r["action"] for r in result.priority_recommendations}
        assert "Upgrade prefetch-dependencies task" in actions

    def test_deduplicates_repeated_semantic_violations(self, sample_records):
        duplicate = replace(sample_records[0], component_name="comp-a")
        result = analyze_csv_report.analyze(sample_records + [duplicate])
        assert result.total_violations == 4


class TestFormatText:
    def test_produces_output(self, sample_records):
        result = analyze_csv_report.analyze(sample_records)
        text = analyze_csv_report.format_text(result)
        assert "CONFORMA VIOLATIONS ANALYSIS" in text
        assert "VIOLATIONS BY CODE" in text
        assert "PRIORITY RECOMMENDATIONS" in text
        assert str(result.total_violations) in text


class TestFormatMarkdown:
    def test_produces_markdown(self, sample_records):
        result = analyze_csv_report.analyze(sample_records)
        md = analyze_csv_report.format_markdown(result)
        assert "# Conforma Violations Analysis" in md
        assert "## Violations by Code" in md
        assert "|" in md


class TestLoadWarningsCsv:
    def test_loads_upcoming_warnings(self, tmp_warnings_csv):
        ref = datetime(2026, 6, 10, tzinfo=timezone.utc)
        warnings = analyze_csv_report.load_warnings_csv(tmp_warnings_csv, threshold_days=21, reference_date=ref)
        codes = {w.code for w in warnings}
        assert "prefetch_dependencies.mode_not_permissive" in codes
        assert "hermetic_task.hermetic" in codes
        assert "future_rule.check" not in codes

    def test_days_until_effective(self, tmp_warnings_csv):
        ref = datetime(2026, 6, 10, tzinfo=timezone.utc)
        warnings = analyze_csv_report.load_warnings_csv(tmp_warnings_csv, threshold_days=21, reference_date=ref)
        hermetic = [w for w in warnings if w.code == "hermetic_task.hermetic"]
        assert len(hermetic) == 1
        assert hermetic[0].days_until_effective == 10

    def test_sets_release_from_stem(self, tmp_warnings_csv):
        ref = datetime(2026, 6, 10, tzinfo=timezone.utc)
        warnings = analyze_csv_report.load_warnings_csv(tmp_warnings_csv, threshold_days=21, reference_date=ref)
        assert all(w.release == "rhoai-3.4" for w in warnings)

    def test_skips_non_warning_invalid_and_future_rows(self, tmp_path):
        path = tmp_path / "mixed-warnings.csv"
        path.write_text(
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            "violation,ignored,img,msg,2026-06-01,ignored.rule,t,d,s\n"
            "warning,bad-date,img,msg,not-a-date,bad.rule,t,d,s\n"
            "warning,future,img,msg,2027-01-01,future.rule,t,d,s\n"
            "warning,current,img,msg,2026-06-15,current.rule,t,d,s\n"
        )
        warnings = analyze_csv_report.load_warnings_csv(
            path, threshold_days=21, reference_date=datetime(2026, 6, 1, tzinfo=timezone.utc)
        )
        assert [warning.component_name for warning in warnings] == ["current"]


class TestLoadWarningsDir:
    def test_loads_from_dir(self, tmp_reports_dir):
        ref = datetime(2026, 6, 10, tzinfo=timezone.utc)
        warnings = analyze_csv_report.load_warnings_dir(tmp_reports_dir, threshold_days=21, reference_date=ref)
        assert len(warnings) > 0

    def test_empty_dir(self, tmp_path):
        warnings = analyze_csv_report.load_warnings_dir(tmp_path)
        assert warnings == []


class TestAnalyzeWithUpcoming:
    def test_includes_upcoming(self, sample_records):
        upcoming = [
            analyze_csv_report.UpcomingViolation(
                component_name="comp-d",
                code="new_rule.check",
                title="New rule",
                message="Will be enforced soon",
                effective_on="2026-06-25",
                days_until_effective=15,
                release="rhoai-3.4",
            ),
        ]
        result = analyze_csv_report.analyze(sample_records, upcoming=upcoming)
        assert len(result.upcoming_violations) == 1
        assert "new_rule.check" in result.upcoming_by_code

    def test_no_upcoming(self, sample_records):
        result = analyze_csv_report.analyze(sample_records)
        assert result.upcoming_violations == []
        assert result.upcoming_by_code == {}

    def test_updates_earliest_date_for_repeated_code(self):
        upcoming = [
            analyze_csv_report.UpcomingViolation(
                component_name="comp-a",
                code="rule.a",
                title="Rule",
                message="m",
                effective_on="2026-07-10",
                days_until_effective=10,
            ),
            analyze_csv_report.UpcomingViolation(
                component_name="comp-b",
                code="rule.a",
                title="Rule",
                message="m",
                effective_on="2026-06-05",
                days_until_effective=5,
            ),
        ]
        result = analyze_csv_report.analyze([], upcoming=upcoming)
        assert result.upcoming_by_code["rule.a"]["earliest_effective_on"] == "2026-06-05"
        assert result.upcoming_by_code["rule.a"]["min_days_remaining"] == 5


class TestFormatTextWithUpcoming:
    def test_includes_upcoming_section(self, sample_records):
        upcoming = [
            analyze_csv_report.UpcomingViolation(
                component_name="comp-d",
                code="new_rule.check",
                title="New rule",
                message="msg",
                effective_on="2026-06-25",
                days_until_effective=15,
                release="rhoai-3.4",
            ),
        ]
        result = analyze_csv_report.analyze(sample_records, upcoming=upcoming)
        text = analyze_csv_report.format_text(result)
        assert "WARNINGS BECOMING VIOLATIONS" in text
        assert "new_rule.check" in text
        assert "15 days" in text


class TestFormatMarkdownWithUpcoming:
    def test_includes_upcoming_section(self, sample_records):
        upcoming = [
            analyze_csv_report.UpcomingViolation(
                component_name="comp-d",
                code="new_rule.check",
                title="New rule",
                message="msg",
                effective_on="2026-06-25",
                days_until_effective=15,
                release="rhoai-3.4",
            ),
        ]
        result = analyze_csv_report.analyze(sample_records, upcoming=upcoming)
        md = analyze_csv_report.format_markdown(result)
        assert "Warnings Becoming Violations" in md
        assert "new_rule.check" in md


class TestAnnotateComp:
    def test_annotates_with_owner(self):
        owners = {"comp-a": "ModelMesh", "comp-b": None}
        assert analyze_csv_report._annotate_comp("comp-a", owners) == "comp-a (ModelMesh)"

    def test_no_annotation_when_none(self):
        owners = {"comp-b": None}
        assert analyze_csv_report._annotate_comp("comp-b", owners) == "comp-b"

    def test_no_annotation_when_missing(self):
        owners = {}
        assert analyze_csv_report._annotate_comp("comp-x", owners) == "comp-x"


class TestLoadComponentOwners:
    def test_loads_from_yaml(self, tmp_path):
        import yaml

        data = {
            "violation_data": {
                "violations_by_component": {
                    "comp-a": {"rules": ["rule.one"], "jira_component": "ModelMesh"},
                    "comp-b": {"rules": ["rule.two"], "jira_component": None},
                }
            }
        }
        yaml_path = tmp_path / "violations.yaml"
        yaml_path.write_text(yaml.dump(data))
        owners = analyze_csv_report._load_component_owners(str(yaml_path))
        assert owners["comp-a"] == "ModelMesh"
        assert owners["comp-b"] is None

    def test_returns_empty_for_missing_file(self, tmp_path):
        owners = analyze_csv_report._load_component_owners(str(tmp_path / "nonexistent.yaml"))
        assert owners == {}


class TestFormatTextWithOwnership:
    def test_annotates_upcoming_components(self, sample_records):
        upcoming = [
            analyze_csv_report.UpcomingViolation(
                component_name="comp-d",
                code="new_rule.check",
                title="New rule",
                message="msg",
                effective_on="2026-06-25",
                days_until_effective=15,
                release="rhoai-3.4",
            ),
        ]
        result = analyze_csv_report.analyze(sample_records, upcoming=upcoming)
        owners = {"comp-d": "Dashboard"}
        text = analyze_csv_report.format_text(result, component_owners=owners)
        assert "comp-d (Dashboard)" in text

    def test_no_annotation_without_owners(self, sample_records):
        result = analyze_csv_report.analyze(sample_records)
        text = analyze_csv_report.format_text(result)
        assert "(Dashboard)" not in text


class TestFormatMarkdownWithOwnership:
    def test_annotates_recommendation_components(self, sample_records):
        result = analyze_csv_report.analyze(sample_records)
        owners = {"comp-a": "Training", "comp-b": "vLLM"}
        md = analyze_csv_report.format_markdown(result, component_owners=owners)
        assert "Training" in md


class TestFormatJson:
    def test_produces_valid_json(self, sample_records):
        import json

        result = analyze_csv_report.analyze(sample_records)
        json_str = analyze_csv_report.format_json(result)
        data = json.loads(json_str)
        assert data["summary"]["total_violations"] == 4
        assert "violations_by_code" in data

    def test_includes_upcoming_in_json(self, sample_records):
        import json

        upcoming = [
            analyze_csv_report.UpcomingViolation(
                component_name="comp-d",
                code="new_rule.check",
                title="New rule",
                message="msg",
                effective_on="2026-06-25",
                days_until_effective=15,
                release="rhoai-3.4",
            ),
        ]
        result = analyze_csv_report.analyze(sample_records, upcoming=upcoming)
        json_str = analyze_csv_report.format_json(result)
        data = json.loads(json_str)
        assert "upcoming_violations" in data
        assert data["upcoming_violations"]["total"] == 1

    def test_includes_component_owners_in_json(self, sample_records):
        import json

        result = analyze_csv_report.analyze(sample_records)
        owners = {"comp-a": "Training", "comp-b": "vLLM", "comp-c": None}
        json_str = analyze_csv_report.format_json(result, component_owners=owners)
        data = json.loads(json_str)
        assert "component_owners" in data
        assert data["component_owners"]["comp-a"] == "Training"
        assert "comp-c" not in data["component_owners"]


class TestContextIntegration:
    """Tests for context-based parameter discovery in main()."""

    def _setup_run_with_csv(self, tmp_path):
        """Create a run directory with context.yaml and a CSV file."""
        run_dir = tmp_path / "20260703-120000"
        run_dir.mkdir()

        csv_content = (
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            'violation,comp-a,quay.io/img:sha,"Task is not hermetic",2026-01-01,'
            "hermetic_task.hermetic,Hermetic build required,desc,Enable hermetic builds\n"
        )
        csv_file = run_dir / "rhoai-3.5-ea.2.csv"
        csv_file.write_text(csv_content)

        context = {
            "application": {"release": "rhoai-3.5-ea.2"},
            "environment": "prod",
            "run": {"run_dir": conforma_context_ops.contract_home(run_dir)},
            "steps": {
                "fetch": {
                    "status": "completed",
                    "csv_files": ["rhoai-3.5-ea.2.csv"],
                },
                "parse": {
                    "status": "completed",
                    "violations_yaml": "violations.yaml",
                },
            },
        }
        context_path = run_dir / "context.yaml"
        context_path.write_text(yaml.dump(context), encoding="utf-8")

        work_dir = tmp_path / ".conforma"
        work_dir.mkdir(exist_ok=True)
        active_link = work_dir / ".conforma-active"
        active_link.symlink_to(run_dir)

        return run_dir, work_dir

    def test_reads_reports_dir_from_context(self, tmp_path, monkeypatch):
        """Zero-arg invocation loads CSV from run directory."""
        run_dir, work_dir = self._setup_run_with_csv(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py"])

        rc = analyze_csv_report.main()
        assert rc == 0

    def test_context_run_persists_default_analysis_artifact(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_csv(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--format", "markdown"])

        assert analyze_csv_report.main() == 0

        artifact = run_dir / "conforma-analysis.md"
        assert artifact.is_file()
        assert "# Conforma Violations Analysis" in artifact.read_text(encoding="utf-8")

    def test_cli_overrides_context(self, tmp_path, monkeypatch, tmp_csv):
        """Explicit --csv overrides context-based discovery."""
        run_dir, work_dir = self._setup_run_with_csv(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--csv", str(tmp_csv)])

        rc = analyze_csv_report.main()
        assert rc == 0

    def test_explicit_run_dir(self, tmp_path, monkeypatch):
        """--run-dir works without symlink."""
        run_dir, _ = self._setup_run_with_csv(tmp_path)
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--run-dir", str(run_dir)])

        rc = analyze_csv_report.main()
        assert rc == 0

    def test_reports_dir_without_warnings(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        (tmp_path / "rhoai.csv").write_text(
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            "violation,comp,img,msg,,rule.a,title,desc,fix\n"
        )
        (tmp_path / "rhoai-warnings.csv").write_text(
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            "warning,comp,img,msg,2099-01-01,rule.a,title,desc,fix\n"
        )
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--reports-dir", str(tmp_path), "--no-warnings"])
        assert analyze_csv_report.main() == 0

        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--reports-dir", str(tmp_path)])
        assert analyze_csv_report.main() == 0

    def test_context_discovers_metadata_file(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_csv(tmp_path)
        (run_dir / "fetch-metadata.json").write_text(
            json.dumps({"releases": {"rhoai-3.5-ea.2": {"source_path": "report.csv", "created_at": ""}}})
        )
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--format", "markdown"])
        assert analyze_csv_report.main() == 0

    def test_context_can_skip_warning_loading(self, tmp_path, monkeypatch):
        _, work_dir = self._setup_run_with_csv(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--no-warnings"])
        assert analyze_csv_report.main() == 0

    def test_context_without_parse_output_and_with_warning(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_csv(tmp_path)
        context_path = run_dir / "context.yaml"
        context = yaml.safe_load(context_path.read_text())
        context["steps"]["parse"].pop("violations_yaml")
        context_path.write_text(yaml.safe_dump(context))
        (run_dir / "rhoai-3.5-ea.2-warnings.csv").write_text(
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            "warning,comp-a,img,msg,2099-01-01,rule.a,title,desc,fix\n"
        )
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py"])
        assert analyze_csv_report.main() == 0

    def test_no_context_requires_explicit_args(self, tmp_path, monkeypatch):
        """Without context and without --csv/--reports-dir, main() exits with error."""
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py"])

        rc = analyze_csv_report.main()
        assert rc == 1

    def test_main_reports_missing_inputs_and_empty_records(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        missing = tmp_path / "missing.csv"
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--csv", str(missing)])
        assert analyze_csv_report.main() == 1

        missing_dir = tmp_path / "missing-dir"
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--reports-dir", str(missing_dir)])
        assert analyze_csv_report.main() == 1

        empty_csv = tmp_path / "empty.csv"
        empty_csv.write_text("type,component_name,image,message,effective_on,code,title,description,solution\n")
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--csv", str(empty_csv)])
        assert analyze_csv_report.main() == 1

    def test_main_writes_json_with_warnings_and_ownership(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        csv_path = tmp_path / "violations.csv"
        csv_path.write_text(
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            "violation,comp,img,msg,,rule.a,title,desc,fix\n"
        )
        (tmp_path / "violations-warnings.csv").write_text(
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            "warning,comp,img,msg,2099-01-01,rule.a,title,desc,fix\n"
        )
        owners = tmp_path / "violations.yaml"
        owners.write_text(
            yaml.safe_dump({"violation_data": {"violations_by_component": {"comp": {"jira_component": "Team"}}}})
        )
        output = tmp_path / "nested" / "report.json"
        monkeypatch.setattr(
            "sys.argv",
            [
                "analyze_csv_report.py",
                "--csv",
                str(csv_path),
                "--violations-yaml",
                str(owners),
                "--format",
                "json",
                "--output",
                str(output),
            ],
        )
        assert analyze_csv_report.main() == 0
        assert json.loads(output.read_text())["component_owners"] == {"comp": "Team"}

    def test_main_metadata_without_release_and_no_warnings(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        csv_path = tmp_path / "violations.csv"
        csv_path.write_text(
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            "violation,comp,img,msg,,rule.a,title,desc,fix\n"
        )
        metadata = tmp_path / "metadata.json"
        metadata.write_text(json.dumps({"releases": {}}))
        monkeypatch.setattr(
            "sys.argv",
            ["analyze_csv_report.py", "--csv", str(csv_path), "--no-warnings", "--metadata-file", str(metadata)],
        )
        assert analyze_csv_report.main() == 0
        assert "requires --release" in capsys.readouterr().err

    def test_main_explicit_missing_run_dir_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr("sys.argv", ["analyze_csv_report.py", "--run-dir", str(tmp_path / "missing")])
        with pytest.raises(FileNotFoundError):
            analyze_csv_report.main()


class TestAdditionalReportCoverage:
    def test_recommendations_include_sha_and_permissive_mode(self, sample_records):
        records = [
            replace(sample_records[0], message='Task "prefetch" sha256:' + "a" * 64),
            replace(sample_records[2], code="prefetch_dependencies.mode_not_permissive"),
        ]
        recommendations = analyze_csv_report.generate_priority_recommendations(
            records, Counter({record.code: 1 for record in records}), {"prefetch": 1}
        )
        assert "sha256:" + "a" * 64 in recommendations[0]["solution"]
        assert any(item["priority"] == 4 for item in recommendations)

    def test_formatters_report_truncated_rpm_details(self):
        details = [{"component": f"comp-{i}", "message": "signature"} for i in range(31)]
        result = analyze_csv_report.AnalysisResult(rpm_signature_details=details)
        assert "and 11 more" in analyze_csv_report.format_text(result)
        assert "and 1 more" in analyze_csv_report.format_markdown(result)

    def test_report_header_handles_fresh_stale_and_invalid_metadata(self, tmp_path, capsys):
        path = tmp_path / "metadata.json"
        path.write_text(
            json.dumps({"releases": {"release": {"source_path": "report.csv", "created_at": "2020-01-01T00:00:00Z"}}})
        )
        assert "Stale report" in analyze_csv_report._build_report_header(str(path), "release", "markdown")
        assert "WARNING: Report is" in analyze_csv_report._build_report_header(str(path), "release", "text")
        path.write_text(json.dumps({"releases": {"release": {"source_path": "report.csv", "created_at": "bad-date"}}}))
        assert "report.csv" in analyze_csv_report._build_report_header(str(path), "release", "text")
        path.write_text("not-json")
        assert analyze_csv_report._build_report_header(str(path), "release", "text") == ""
        assert "Could not read metadata" in capsys.readouterr().err
        path.write_text(json.dumps({"releases": {}}))
        assert analyze_csv_report._build_report_header(str(path), "release", "text") == ""
        path.write_text(json.dumps({"releases": {"release": {"created_at": ""}}}))
        assert analyze_csv_report._build_report_header(str(path), "release", "text") == ""
        path.write_text(
            json.dumps(
                {
                    "releases": {
                        "release": {"source_path": "report.csv", "created_at": datetime.now(timezone.utc).isoformat()}
                    }
                }
            )
        )
        assert "Report: report.csv" in analyze_csv_report._build_report_header(str(path), "release", "text")

    def test_report_header_handles_fresh_report(self, tmp_path):
        path = tmp_path / "metadata.json"
        path.write_text(json.dumps({"releases": {"release": {"source_path": "report.csv", "created_at": ""}}}))
        header = analyze_csv_report._build_report_header(str(path), "release", "text")
        assert "(unknown date)" in header

    def test_main_reports_current_warning_and_metadata_header(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        csv_path = tmp_path / "violations.csv"
        csv_path.write_text(
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            "violation,comp,img,msg,,rule.a,title,desc,fix\n"
        )
        effective = (datetime.now(timezone.utc).date()).isoformat()
        (tmp_path / "violations-warnings.csv").write_text(
            "type,component_name,image,message,effective_on,code,title,description,solution\n"
            f"warning,comp,img,msg,{effective},rule.a,title,desc,fix\n"
        )
        metadata = tmp_path / "metadata.json"
        metadata.write_text(json.dumps({"releases": {"release": {"source_path": "report.csv", "created_at": ""}}}))
        monkeypatch.setattr(
            "sys.argv",
            ["analyze_csv_report.py", "--csv", str(csv_path), "--release", "release", "--metadata-file", str(metadata)],
        )
        assert analyze_csv_report.main() == 0
        assert "Report: report.csv" in capsys.readouterr().out


def test_analyze_script_entrypoint_invokes_main(monkeypatch):
    monkeypatch.setattr("sys.argv", ["analyze_csv_report.py"])
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_path(analyze_csv_report.__file__, run_name="__main__")
    assert exc_info.value.code == 1
