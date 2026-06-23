"""
Tests for logger utilities.

Covers setup_logging, get_logger, LoggerMixin, and log_method_call.
"""
import logging
from unittest.mock import MagicMock, patch

import pytest

from app.utils.logger import LoggerMixin, get_logger, log_method_call, setup_logging


class TestSetupLogging:
    """Test setup_logging configuration."""

    def test_sets_log_level_from_settings(self):
        """Test that setup_logging uses settings.log_level."""
        with patch("app.utils.logger.settings") as mock_settings:
            mock_settings.log_level = "DEBUG"
            # Remove existing handlers so basicConfig actually applies
            root = logging.getLogger()
            root.handlers.clear()
            root.setLevel(logging.WARNING)  # reset before

            setup_logging()

            assert root.level == logging.DEBUG
            # Restore
            root.setLevel(logging.WARNING)

    def test_defaults_to_info_on_invalid_level(self):
        """Test that setup_logging defaults to INFO on invalid level."""
        with patch("app.utils.logger.settings") as mock_settings:
            mock_settings.log_level = "INVALID_LEVEL"
            root = logging.getLogger()
            root.handlers.clear()
            root.setLevel(logging.WARNING)

            setup_logging()

            assert root.level == logging.INFO
            # Restore
            root.setLevel(logging.WARNING)

    def test_configures_stream_handler(self):
        """Test that setup_logging adds a StreamHandler."""
        with patch("app.utils.logger.settings") as mock_settings:
            mock_settings.log_level = "INFO"
            root = logging.getLogger()
            root.handlers.clear()
            root.setLevel(logging.WARNING)

            setup_logging()

            # Should have at least one StreamHandler
            has_stream = any(
                isinstance(h, logging.StreamHandler) for h in root.handlers
            )
            assert has_stream
            # Restore
            root.handlers.clear()
            root.setLevel(logging.WARNING)

    def test_sets_log_format(self):
        """Test that setup_logging sets the expected log format."""
        with patch("app.utils.logger.settings") as mock_settings:
            mock_settings.log_level = "INFO"
            root = logging.getLogger()
            root.handlers.clear()
            root.setLevel(logging.WARNING)

            setup_logging()

            # Check that at least one handler has a formatter
            stream_handlers = [
                h for h in root.handlers if isinstance(h, logging.StreamHandler)
            ]
            assert len(stream_handlers) > 0
            assert stream_handlers[0].formatter is not None
            # Restore
            root.handlers.clear()
            root.setLevel(logging.WARNING)


class TestGetLogger:
    """Test get_logger function."""

    def test_returns_logger_with_name(self):
        """Test that get_logger returns a logger with the given name."""
        logger = get_logger("test_module")
        assert isinstance(logger, logging.Logger)
        assert logger.name == "test_module"

    def test_returns_different_loggers_for_different_names(self):
        """Test that get_logger returns different loggers for different names."""
        logger1 = get_logger("module_a")
        logger2 = get_logger("module_b")
        assert logger1 is not logger2
        assert logger1.name != logger2.name

    def test_returns_same_logger_for_same_name(self):
        """Test that get_logger returns the same logger for the same name."""
        logger1 = get_logger("shared_module")
        logger2 = get_logger("shared_module")
        assert logger1 is logger2


class TestLoggerMixin:
    """Test LoggerMixin class."""

    def test_logger_property_returns_class_named_logger(self):
        """Test that logger property returns a logger named after the class."""

        class MyClass(LoggerMixin):
            pass

        obj = MyClass()
        logger = obj.logger
        assert isinstance(logger, logging.Logger)
        assert logger.name == "MyClass"

    def test_logger_property_different_classes(self):
        """Test that different classes get different loggers."""

        class ClassA(LoggerMixin):
            pass

        class ClassB(LoggerMixin):
            pass

        logger_a = ClassA().logger
        logger_b = ClassB().logger
        assert logger_a.name == "ClassA"
        assert logger_b.name == "ClassB"

    def test_logger_is_cached_property(self):
        """Test that logger property returns consistent logger."""

        class CachedClass(LoggerMixin):
            pass

        obj = CachedClass()
        logger1 = obj.logger
        logger2 = obj.logger
        assert logger1 is logger2


class TestLogMethodCall:
    """Test log_method_call function."""

    def test_logs_method_call_with_args(self):
        """Test that log_method_call logs method name and arguments."""
        mock_obj = MagicMock()
        mock_obj.__class__.__name__ = "TestClass"
        mock_method = MagicMock()
        mock_method.__name__ = "test_method"
        mock_method.__self__ = mock_obj

        with patch("app.utils.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            log_method_call(mock_method, "arg1", "arg2", key="value")

            mock_get_logger.assert_called_once_with("TestClass")
            mock_logger.debug.assert_called_once()
            log_msg = mock_logger.debug.call_args[0][0]
            assert "test_method" in log_msg
            assert "arg1" in log_msg
            assert "arg2" in log_msg
            assert "key" in log_msg

    def test_logs_method_call_no_args(self):
        """Test log_method_call with no arguments."""
        mock_obj = MagicMock()
        mock_obj.__class__.__name__ = "SimpleClass"
        mock_method = MagicMock()
        mock_method.__name__ = "simple_method"
        mock_method.__self__ = mock_obj

        with patch("app.utils.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger

            log_method_call(mock_method)

            mock_logger.debug.assert_called_once()
            log_msg = mock_logger.debug.call_args[0][0]
            assert "simple_method" in log_msg
