import path from 'node:path';
import js from '@eslint/js';
import svelte from 'eslint-plugin-svelte';
import { defineConfig, includeIgnoreFile } from 'eslint/config';
import globals from 'globals';
import ts from 'typescript-eslint';

const gitignorePath = path.resolve(import.meta.dirname, '.gitignore');

export default defineConfig(
	includeIgnoreFile(gitignorePath),
	js.configs.recommended,
	ts.configs.recommendedTypeChecked,
	svelte.configs.recommended,
	{
		languageOptions: {
			parserOptions: { projectService: true },
			globals: { ...globals.browser, ...globals.node }
		},
		rules: {
			// typescript-eslint strongly recommend that you do not use the no-undef lint rule on TypeScript projects.
			// see: https://typescript-eslint.io/troubleshooting/faqs/eslint/#i-get-errors-from-the-no-undef-rule-about-global-variables-not-being-defined-even-though-there-are-no-typescript-errors
			"no-undef": 'off'
		}
	},
	{
		files: ['**/*.svelte', '**/*.svelte.ts', '**/*.svelte.js'],
		languageOptions: {
			parserOptions: {
				projectService: true,
				extraFileExtensions: ['.svelte'],
				parser: ts.parser
			}
		}
	},
	{
		// ESLint loses Svelte types in these generated components. svelte-check still checks them.
		files: [
			'src/lib/shared/ui/input/input.svelte',
			'src/lib/shared/ui/input-group/input-group-{button,input,textarea}.svelte',
			'src/lib/shared/ui/range-calendar/range-calendar.svelte',
			'src/lib/shared/ui/range-calendar/range-calendar-{caption,month-select,year-select,next-button,prev-button}.svelte',
			'src/lib/shared/ui/toggle-group/*.svelte'
		],
		extends: [ts.configs.disableTypeChecked]
	},
	{
		files: ['src/lib/shared/ui/button/button.svelte'],
		rules: { 'svelte/no-navigation-without-resolve': 'off' }
	}
);
