import { defineCollection } from 'astro:content';
import { z } from 'astro/zod';
import { docsLoader } from '@astrojs/starlight/loaders';
import { docsSchema } from '@astrojs/starlight/schema';
import { toolsLoader } from './data/tools-loader';

export const collections = {
	docs: defineCollection({
		loader: docsLoader(),
		schema: docsSchema({
			extend: z.object({
				// A short handwritten note under the page title (components/PageTitle.astro). Only a
				// few words that repeat a fact from the page; at most one per page.
				note: z.string().max(32).optional(),
			}),
		}),
	}),
	tools: defineCollection({ loader: toolsLoader() }),
};
