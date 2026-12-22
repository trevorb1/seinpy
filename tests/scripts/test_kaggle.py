from pathlib import Path

import polars as pl
import pytest

from seinpy.scripts.kaggle import KaggleScriptExtractor

TEST_DIR = Path(__file__).parent.parent.resolve()  # tests/


@pytest.fixture
def kaggle_extractor(monkeypatch):
    fake_zip_folder = Path(TEST_DIR, "scripts", "fixtures", "kaggle")
    monkeypatch.setattr(
        "seinpy.scripts.kaggle.KaggleScriptExtractor._download_data",
        lambda *a, **k: fake_zip_folder,
    )

    return KaggleScriptExtractor()


class TestKaggleScriptExtractor:
    def test_download_data_returns_mocked_path(self, kaggle_extractor):
        assert kaggle_extractor.zip_folder == Path(
            TEST_DIR, "scripts", "fixtures", "kaggle"
        )

    def test_download_data(self, monkeypatch):
        """Test that _download_data calls kagglehub.dataset_download and returns the path.

        Can not use the kaggle_extractor fixture because it calls _download_data itself.
        """
        expected_path = Path("/fake/kaggle/path")

        def mock_dataset_download(dataset_name):
            assert dataset_name == "thec03u5/seinfeld-chronicles"
            return str(expected_path)

        monkeypatch.setattr(
            "seinpy.scripts.kaggle.kagglehub.dataset_download", mock_dataset_download
        )
        monkeypatch.setattr(
            "seinpy.scripts.kaggle.KaggleScriptExtractor._get_raw_data",
            lambda self: pl.DataFrame(),
        )

        extractor = KaggleScriptExtractor()
        result = extractor._download_data()

        assert result == str(expected_path)

    def test_read_script(self, kaggle_extractor):
        script = kaggle_extractor._read_script()
        assert isinstance(script, pl.LazyFrame)
        df = script.collect()

        assert len(df) > 0

        expected_columns = ["speaker", "dialogue", "episode_num", "episode_id"]
        assert all(col in df.columns for col in expected_columns)

        unique_episode_ids = df["episode_id"].unique().sort().to_list()
        assert unique_episode_ids == ["S01E01", "S01E02", "S01E03", "S01E04"]

        unique_episode_nums = df["episode_num"].unique().sort().to_list()
        assert unique_episode_nums == [1, 2, 3, 4]

    def test_read_script_splits_joined_speakers(self, kaggle_extractor, tmp_path):
        """Repair the known speaker boundary while preserving surrounding rows."""
        (tmp_path / "scripts.csv").write_text(
            ",Character,Dialogue,EpisodeNo,SEID,Season\n"
            "0,ELAINE,Before.,10,S09E10,9\n"
            "1,WOMAN,I saw JERRY yesterday. JERRY Thanks for coming.,10,S09E10,9\n"
            "2,WOMAN,I saw JERRY yesterday.,10,S09E10,9\n"
            "3,WOMAN,Welcome. JERRY Thanks for coming.,11,S09E11,9\n",
            encoding="utf-8",
        )
        kaggle_extractor.zip_folder = tmp_path

        assert (
            kaggle_extractor._read_script()
            .select("episode_id", "line_type", "speaker", "dialogue")
            .collect()
            .rows()
        ) == [
            ("S09E10", "dialogue", "ELAINE", "Before."),
            ("S09E10", "dialogue", "WOMAN", "I saw JERRY yesterday."),
            ("S09E10", "dialogue", "JERRY", "Thanks for coming."),
            ("S09E10", "dialogue", "WOMAN", "I saw JERRY yesterday."),
            ("S09E11", "dialogue", "WOMAN", "Welcome. JERRY Thanks for coming."),
        ]

    @pytest.mark.parametrize(
        "speaker, dialogue, expected",
        [
            # settings
            ("[Setting", "Night club]", ("setting", None, "Night club")),
            ("[Setting", "Apartment}", ("setting", None, "Apartment")),
            ("[Cut To", "Armstrongs] ", ("setting", None, "Armstrongs")),
            ("(Scene", "At Elaines (AGAIN))", ("setting", None, "At Elaines (AGAIN)")),
            # directions
            (
                "[Yankee Stadium",
                "Payroll Office]",
                ("direction", None, "[Yankee Stadium: Payroll Office]"),
            ),
            (
                "(The clock says 9",
                "15 - they overslept)",
                ("direction", None, "(The clock says 9:15 - they overslept)"),
            ),
            (
                "[At JERRY",
                "'s. He's on the phone]",
                ("direction", None, "[At JERRY:'s. He's on the phone]"),
            ),
            (
                "(Plays music (Foghat",
                "Slow Ride) loudly)",
                ("direction", None, "(Plays music (Foghat: Slow Ride) loudly)"),
            ),
            ("[They arrive.", "", ("direction", None, "[They arrive.")),
            # unchanged
            ("JERRY", "(sighs) Hi. ", ("dialogue", "JERRY", "(sighs) Hi. ")),
            ("JERRY (to Elaine)", "Hi.", ("dialogue", "JERRY (to Elaine)", "Hi.")),
            (
                "(Alison through phone)",
                "Hello?",
                ("dialogue", "(Alison through phone)", "Hello?"),
            ),
        ],
    )
    def test_classify_lines(self, speaker, dialogue, expected):
        df = pl.LazyFrame({"speaker": [speaker], "dialogue": [dialogue]})
        actual = KaggleScriptExtractor._classify_lines(df).collect()
        assert actual.select("line_type", "speaker", "dialogue").row(0) == expected

    def test_read_episode_info(self, kaggle_extractor):
        episode_info = kaggle_extractor._read_episode_info()
        assert isinstance(episode_info, pl.LazyFrame)
        df = episode_info.collect()

        assert len(df) > 0

        expected_columns = ["episode_num", "episode_id", "episode_title"]
        assert all(col in df.columns for col in expected_columns)

        unique_episode_ids = df["episode_id"].unique().sort().to_list()
        assert unique_episode_ids == [
            "S01E01",
            "S01E02",
            "S01E03",
            "S01E04",
            "S04E23",
            "S04E24",
        ]

        unique_episode_nums = df["episode_num"].unique().sort().to_list()
        assert unique_episode_nums == [1, 2, 3, 4, 24, 25]

        unique_episode_titles = df["episode_title"].to_list()
        assert unique_episode_titles == [
            "Good News, Bad News",
            "The Stakeout",
            "The Robbery",
            "Male Unbonding",
            "The Pilot (1)",
            "The Pilot (2)",
        ]

    def test_correct_pilot_episode_id(self, kaggle_extractor):
        raw = pl.LazyFrame(
            {
                "episode_id": [
                    "S01E01",
                    "S01E01",
                    "S01E02",
                    "S01E03",
                    "S04E23",
                    "S04E24",
                ],
                "episode_title": [
                    "Good News, Bad News",
                    "The Stakeout",
                    "The Robbery",
                    "Male Unbonding",
                    "The Pilot (1)",
                    "The Pilot (2)",
                ],
                "episode_num": [1, 1, 2, 3, 23, 24],
            }
        )
        corrected = kaggle_extractor._correct_info_pilot_episode_id(raw)
        assert isinstance(corrected, pl.LazyFrame)
        corrected = corrected.collect()

        episode_ids = corrected["episode_id"].unique().sort().to_list()
        assert episode_ids == [
            "S01E01",
            "S01E02",
            "S01E03",
            "S01E04",
            "S04E23",
            "S04E24",
        ]

    def test_adjust_episode_num_assertion_error(self, kaggle_extractor):
        duplicate_pilot = pl.LazyFrame(
            {
                "episode_id": ["S01E01", "S01E01"],
                "episode_num": [1, 1],
            }
        )
        with pytest.raises(AssertionError):
            kaggle_extractor._adjust_episode_num(duplicate_pilot)

    def test_adjust_episode_num(self, kaggle_extractor):
        adjusted = pl.LazyFrame(
            {
                "episode_id": [
                    "S01E01",
                    "S01E02",
                    "S01E03",
                    "S01E04",
                    "S04E23",
                    "S04E24",
                ],
                "episode_title": [
                    "Good News, Bad News",
                    "The Stakeout",
                    "The Robbery",
                    "Male Unbonding",
                    "The Pilot (1)",
                    "The Pilot (2)",
                ],
                "episode_num": [1, 1, 2, 3, 23, 24],
            }
        )
        corrected = kaggle_extractor._adjust_episode_num(adjusted)
        assert isinstance(corrected, pl.LazyFrame)

        corrected = corrected.collect()
        episode_nums = corrected["episode_num"].unique().sort().to_list()
        assert episode_nums == [1, 2, 3, 4, 24, 25]

    def test_correct_2_part_episodes(self, kaggle_extractor):
        original = kaggle_extractor._read_episode_info()
        corrected = kaggle_extractor._correct_2_part_episodes(original)
        assert isinstance(corrected, pl.LazyFrame)

        corrected = corrected.collect()
        episode_titles = corrected["episode_title"].to_list()

        assert episode_titles == [
            "Good News, Bad News",
            "The Stakeout",
            "The Robbery",
            "Male Unbonding",
            "The Pilot",
            "The Pilot",
        ]

    def test_extract_script_by_episode_id(self, kaggle_extractor):
        script = kaggle_extractor.extract_script(episode_id="S01E01")
        assert isinstance(script, pl.LazyFrame)
        df = script.collect()

        assert len(df) > 0

        expected_columns = ["speaker", "dialogue", "episode_num", "episode_id"]
        assert all(col in df.columns for col in expected_columns)

        unique_episode_ids = df["episode_id"].unique().sort().to_list()
        assert unique_episode_ids == ["S01E01"]

    def test_extract_script_by_episode_num(self, kaggle_extractor):
        script = kaggle_extractor.extract_script(episode_num=1)
        assert isinstance(script, pl.LazyFrame)
        df = script.collect()

        assert len(df) > 0

        expected_columns = ["speaker", "dialogue", "episode_num", "episode_id"]
        assert all(col in df.columns for col in expected_columns)

        unique_episode_nums = df["episode_num"].unique().sort().to_list()
        assert unique_episode_nums == [1]

    def test_extract_script_by_episode_title(self, kaggle_extractor):
        script = kaggle_extractor.extract_script(episode_title="Good News, Bad News")
        assert isinstance(script, pl.LazyFrame)
        df = script.collect()

        assert len(df) > 0

        expected_columns = ["speaker", "dialogue", "episode_num", "episode_id"]
        assert all(col in df.columns for col in expected_columns)

        unique_episode_titles = df["episode_title"].unique().to_list()
        assert unique_episode_titles == ["Good News, Bad News"]

    def test_extract_script_error_multiple_episodes_found(self, kaggle_extractor):
        """Test that extract_script raises ValueError when multiple episodes match."""
        schema = kaggle_extractor.data.collect_schema()
        corrupted_row = pl.LazyFrame(
            {
                "episode_num": pl.Series([999], dtype=schema["episode_num"]),
                "episode_title": pl.Series(
                    ["The Seinfeld Chronicles"], dtype=schema["episode_title"]
                ),
                "episode_id": pl.Series(["S01E01"], dtype=schema["episode_id"]),
                "line_type": pl.Series(["dialogue"], dtype=schema["line_type"]),
                "speaker": pl.Series(["JERRY"], dtype=schema["speaker"]),
                "dialogue": pl.Series(["Duplicate"], dtype=schema["dialogue"]),
            }
        ).select(schema.names())
        kaggle_extractor.data = pl.concat([kaggle_extractor.data, corrupted_row])
        with pytest.raises(ValueError, match="More or less than one episode found"):
            kaggle_extractor.extract_script(episode_id="S01E01")

    def test_extract_script_error_no_script_found(self, kaggle_extractor):
        """Test that extract_script raises ValueError when no script is found."""
        with pytest.raises(ValueError, match="More or less than one episode found"):
            kaggle_extractor.extract_script(episode_id="S06E14")

    def test_extract_script_error(self, kaggle_extractor):
        with pytest.raises(ValueError):
            kaggle_extractor.extract_script()

    def test_extract_season_and_episode(self):
        df = pl.LazyFrame({"episode_id": ["S01E02", "S04E23"]})
        extracted = KaggleScriptExtractor._extract_season_and_episode(df).collect()
        assert extracted["season_num"].to_list() == [1, 4]
        assert extracted["ep_num"].to_list() == [2, 23]

        extracted_custom = KaggleScriptExtractor._extract_season_and_episode(
            df, season_col="season", episode_col="episode"
        ).collect()
        assert extracted_custom["season"].to_list() == [1, 4]
        assert extracted_custom["episode"].to_list() == [2, 23]

    def test_increment_season_one_id(self):
        df = pl.LazyFrame(
            {
                "episode_id": ["S01E01", "S01E02", "S02E01"],
                "season_num": [1, 1, 2],
                "ep_num": [1, 2, 1],
            }
        )
        result = KaggleScriptExtractor._increment_season_one_id(df).collect()
        assert result["episode_id"].to_list() == ["S01E02", "S01E03", "S02E01"]

    def test_increment_season_one_num(self):
        df = pl.LazyFrame(
            {
                "episode_num": [0, 1, 1],
                "season_num": [1, 1, 2],
            }
        )
        result = KaggleScriptExtractor._increment_season_one_num(df).collect()
        assert result["episode_num"].to_list() == [1, 2, 1]
