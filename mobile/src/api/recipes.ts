/** R2 best sellers and R4 size groups (backend/stock/recipe_views.py). */

export type BestSellerDish = {
  id: number;
  name: string;
  group: string;
  price: string;
  /** Whole percent of made-here sales over the last 30 days; null before there are any sales. */
  share_pct: number | null;
  /** True once the dish has at least one main item. */
  set_up: boolean;
};

export type BestSellers = {
  basis: 'sales' | 'best_seller' | 'menu';
  dishes: BestSellerDish[];
  done: number;
  total: number;
  top_share_pct: number | null;
  others: number;
  all_top_done: boolean;
  next_dish_id: number | null;
  needs_recipe_total: number;
};

export type SizeLine = {
  stock_item: number;
  name: string;
  unit: string;
  quantity: string;
  display_quantity: string;
  display_unit: string;
  is_consumable: boolean;
};

export type SizeMember = {
  sell_item: number;
  name: string;
  selling_price: string;
  factor: string;
  count: string | null;
  is_base: boolean;
  is_manual: boolean;
  recipe_status: string;
  ingredients: SizeLine[];
};

export type SizeGroup = {
  id: number;
  name: string;
  unit_word: string;
  members: SizeMember[];
  per_unit: SizeLine[];
};

export type SizeSuggestion = {
  name: string;
  unit_word: string;
  source: 'numbers' | 'words';
  members: {
    sell_item: number;
    name: string;
    factor: string;
    count: string | null;
    is_base: boolean;
  }[];
};

export type SizeGroups = { groups: SizeGroup[]; suggestions: SizeSuggestion[] };

/** One suggested item for a dish from "Suggest with AI" (main items only, at most 3 + 2 extras). */
export type SuggestedItem = {
  name: string;
  amount: number;
  unit: string;
  role: string;
  matched_stock_item_id: number | null;
};

export type DishSuggestion = {
  dish_name: string;
  ingredients: SuggestedItem[];
  extras: SuggestedItem[];
};
