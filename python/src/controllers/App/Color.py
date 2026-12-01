# coding: utf-8

# Import libraries
import os

# ANSI colors (disabled when the NO_COLOR environment variable is set)
ENABLED = 'NO_COLOR' not in os.environ

class Fore:
    GREEN  = '\033[32m' if ENABLED else ''
    YELLOW = '\033[33m' if ENABLED else ''
    RED    = '\033[31m' if ENABLED else ''

class Style:
    RESET_ALL = '\033[0m' if ENABLED else ''
