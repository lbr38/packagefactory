# coding: utf-8

# Import libraries
import copy
import subprocess

class Utils:
    #-----------------------------------------------------------------------------------------------
    #
    #   Run a command, return its exit code and its output (stdout and stderr merged)
    #
    #-----------------------------------------------------------------------------------------------
    def run(self, command: list, cwd: str = None, env: dict = None):
        try:
            result = subprocess.run(
                command,
                cwd    = cwd,
                env    = env,
                stdout = subprocess.PIPE,
                stderr = subprocess.STDOUT
            )
        except OSError as e:
            raise Exception('could not run ' + command[0] + ': ' + str(e))

        return result.returncode, result.stdout.decode('utf-8', 'replace')


    #-----------------------------------------------------------------------------------------------
    #
    #   Run a command and raise an exception (with its output) if it fails
    #
    #-----------------------------------------------------------------------------------------------
    def runOrFail(self, command: list, cwd: str = None, env: dict = None):
        returnCode, output = self.run(command, cwd, env)

        if returnCode != 0:
            raise Exception('command "' + ' '.join(command) + '" failed (exit code ' + str(returnCode) + '):\n' + output.rstrip())

        return output


    #-----------------------------------------------------------------------------------------------
    #
    #   Return a copy of base, recursively merged with override
    #   (dictionaries are merged, any other value, lists included, is replaced)
    #
    #-----------------------------------------------------------------------------------------------
    def deepMerge(self, base: dict, override: dict):
        result = copy.deepcopy(base)

        for key, value in override.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = self.deepMerge(result[key], value)
            else:
                result[key] = copy.deepcopy(value)

        return result
