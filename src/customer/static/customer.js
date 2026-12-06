/**
 * @file Customer-facing ordering interface for the Panda Express web kiosk.
 * Builds the customer menu, meal selections, cart, checkout, and order history.
 * Talks to the JSON API for menu items, price quotes, orders, session identity,
 * and rewards, and mirrors cart and checkout retry state in localStorage.
 */

'use strict';

/**
 * Find an interface element by its ID.
 * @param {string} id - Element ID in the page markup.
 * @returns {HTMLElement} The matching element.
 */
const $ = id => document.getElementById(id);

/**
 * Format an amount as US dollars.
 * @param {number|string} value - Amount to format.
 * @returns {string} The amount rendered as a USD currency string.
 */
const currency = value => new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD'
}).format(value);

/**
 * Format a points count with thousands separators.
 * @param {number|string} value - Points balance or amount.
 * @returns {string} The count formatted for the en-US locale.
 */
const formatPoints = value => Number(value).toLocaleString('en-US');

/**
 * Return whole points for a pre-tax subtotal, matching the server (partial points dropped).
 * @param {number|string} subtotal - Pre-tax order subtotal in dollars.
 * @param {number} rate - Points earned per dollar spent.
 * @returns {number} Whole reward points earned by the subtotal.
 */
const pointsFor = (subtotal, rate) => Math.floor(Math.round(Number(subtotal) * 100) * rate / 100);

/**
 * Convert menu names to title case.
 * @param {string} text - Raw item or category name, usually uppercase from the database.
 * @returns {string} The name with each word capitalized.
 */
const title = text => text.toLowerCase().replace(/\b\w/g, c => c.toUpperCase());

/**
 * Create an element with optional text and a CSS class.
 * @param {string} tag - HTML tag name for the new element.
 * @param {string} [text] - Text content; skipped when undefined.
 * @param {string} [className] - CSS class to assign, if any.
 * @returns {HTMLElement} The detached element.
 */
const node = (tag, text, className) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
};

/**
 * Read saved browser state or return the supplied fallback.
 * @param {string} key - localStorage key to read.
 * @param {*} fallback - Value returned when the key is missing or cannot be parsed.
 * @returns {*} The parsed stored value, or the fallback.
 */
function saved(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}
const state = {
  items: [],
  cart: saved('panda-cart', []),
  category: 'Meals',
  quote: null,
  customer: null,
  guest: false,
  revision: 0,
  pending: saved('panda-checkout', null),
  busy: false
};
if (!Array.isArray(state.cart)) state.cart = [];
let csrf = document.querySelector('meta[name="csrf-token"]').content;

/**
 * Send an API request and surface server error messages.
 * Sends a GET when no body is given, otherwise a JSON POST carrying the CSRF token.
 * @param {string} path - API endpoint path.
 * @param {object} [body] - JSON payload for a POST; omit for a GET request.
 * @returns {Promise<object>} The parsed JSON response body.
 * @throws {Error} Error with `status` set to the HTTP status when the server rejects the request.
 */
async function api(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': csrf
    },
    body: JSON.stringify(body)
  };
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error || 'Something went wrong. Please try again.');
    error.status = response.status;
    throw error;
  }
  return result;
}

/**
 * Save the cart and checkout retry state in browser storage.
 * Writes the `panda-cart` and `panda-checkout` localStorage keys; storage
 * failures are ignored so ordering still works when storage is unavailable.
 */
function persist() {
  try {
    localStorage.setItem('panda-cart', JSON.stringify(state.cart));
    if (state.pending) localStorage.setItem('panda-checkout', JSON.stringify(state.pending));
    else localStorage.removeItem('panda-checkout');
  } catch {
    /* The order still works when browser storage is unavailable. */ }
}

/**
 * Build an accessible menu photo with a missing-image fallback.
 * @param {object} item - Menu item with `name` and optional `image` fields.
 * @param {string} [className] - CSS class for the placeholder used when there is no image.
 * @returns {HTMLElement} An <img> that swaps to a placeholder on load error, or the placeholder itself.
 */
function photo(item, className) {
  if (!item.image) return node('div', 'Photo coming soon', className || 'photo-placeholder');
  const img = node('img');
  img.src = '/images/' + encodeURIComponent(item.image);
  // Describe the actual photo; every menu and meal-choice image uses this helper.
  const descriptions = {
    'SOY SAUCE.png': 'Panda Express soy sauce in a sealed, clear packet',
    'POTSTICKER SAUCE.png': 'Panda Express potsticker sauce in a sealed, clear packet',
  };
  img.alt = descriptions[item.image] || `Photo of ${title(item.name)}`;
  img.loading = 'lazy';
  img.addEventListener('error', () => img.replaceWith(node('div', 'Photo coming soon',
    'photo-placeholder')));
  return img;
}

/**
 * Open the welcome sign-in/guest dialog if it is not already open.
 */
function showWelcome() {
  if (!$('welcome').open) $('welcome').showModal();
}

/**
 * Refresh customer identity and account controls from the session.
 * Fetches /api/session, updates the CSRF token, header identity text, account
 * button, rewards panel, and history visibility, and opens the welcome dialog
 * for anonymous visitors. Re-renders the redeem tab when it is showing.
 * @returns {Promise<void>}
 */
async function loadIdentity() {
  const data = await api('/api/session');
  csrf = data.csrf;
  state.customer = data.customer;
  $('history-button').hidden = !data.customer;
  if (!data.customer) {
    $('history-orders').replaceChildren();
    $('history-dialog').close();
  }
  state.guest = data.guest;
  $('identity').textContent = data.customer ?
    `${data.customer.full_name} · ${data.customer.tier} · ${formatPoints(data.customer.points)} points` :
    data.guest ? 'Ordering as a guest' : 'Welcome to Panda';
  $('account-button').textContent = data.customer ? 'Sign out' : 'Log in';
  renderRewards();
  if (state.items.length && state.category === REDEEM_TAB) renderMenu();
  if (!data.customer && !data.guest) showWelcome();
}
/**
 * Show the signed-in customer's status, balance, and progress, or a sign-in prompt for guests.
 * Toggles the #rewards and #rewards-guest panels and fills tier, points, earn
 * rate, and next-tier progress; also refreshes the checkout points estimate.
 */
function renderRewards() {
  const customer = state.customer;
  $('rewards').hidden = !customer;
  $('rewards-guest').hidden = !!customer;
  if (customer) {
    $('rewards-tier').textContent = customer.tier;
    $('rewards-points').textContent = formatPoints(customer.points);
    $('rewards-rate').textContent =
      `You earn ${customer.points_per_dollar} points for every $1 spent before tax.`;
    const spent = Number(customer.lifetime_spend);
    if (customer.next_tier) {
      const goal = spent + Number(customer.spend_to_next_tier);
      $('rewards-progress').hidden = false;
      $('rewards-progress').max = goal;
      $('rewards-progress').value = spent;
      $('rewards-next').textContent =
        `Spend ${currency(customer.spend_to_next_tier)} more to reach ${customer.next_tier} ` +
        `(${currency(spent)} of ${currency(goal)}).`;
    } else {
      $('rewards-progress').hidden = true;
      $('rewards-next').textContent = `You've reached our top status. ${currency(spent)} spent.`;
    }
  }
  renderPointsEstimate();
}

/**
 * Show how many points the current quote will earn for a signed-in customer.
 * Toggles the #points-row element and fills #points-estimate.
 */
function renderPointsEstimate() {
  const show = !!(state.customer && state.quote);
  $('points-row').hidden = !show;
  if (show) $('points-estimate').textContent =
    '+' + formatPoints(pointsFor(state.quote.subtotal, state.customer.points_per_dollar));
}

const REDEEM_TAB = 'Redeem points';

// Payment choices; nothing is charged online, the customer pays at the counter.
const PAYMENT_LABELS = {
  card: 'Card',
  cash: 'Cash',
  mobile: 'Mobile pay'
};
const PAYMENT_INSTRUCTIONS = {
  card: 'Pay by card at the counter.',
  cash: 'Pay with cash at the counter.',
  mobile: 'Pay with your phone at the counter.'
};

/**
 * Return the payment radio buttons in the checkout dialog.
 * @returns {HTMLInputElement[]} The radio inputs named "payment".
 */
function paymentInputs() {
  return [...document.querySelectorAll('input[name="payment"]')];
}

/**
 * Show the payment choice for orders with something to pay, restoring any earlier pick.
 * Hides the payment field for $0 orders and locks the radios while a pending
 * order is being retried, since a retry must resend the same order.
 * @param {object} quote - Server order quote with a string `total` field.
 */
function showPaymentChoice(quote) {
  const due = quote.total !== '0.00';
  $('payment-field').hidden = !due;
  $('checkout-note').textContent = due ? 'Your order will be sent to the restaurant.' :
    "Your order will be sent to the restaurant. There's nothing to pay.";
  const chosen = state.pending?.payment_method || saved('panda-payment', null);
  for (const input of paymentInputs()) {
    input.checked = input.value === chosen;
    // A retry must resend the same order, so the choice is locked once it is sent.
    input.disabled = !!state.pending;
  }
}

/**
 * Points a cart line's redeemed meals will spend (0 for paid lines).
 * @param {object} line - Cart line with `id`, `quantity`, and optional `redeem` flag.
 * @returns {number} Total points the line costs.
 */
function linePoints(line) {
  if (!line.redeem) return 0;
  const item = state.items.find(i => i.id === line.id);
  return (item?.redeem_points || 0) * line.quantity;
}

/**
 * Points the signed-in customer can still spend after the meals already in the cart.
 * @returns {number} Remaining redeemable points, or 0 when no customer is signed in.
 */
function pointsAvailable() {
  if (!state.customer) return 0;
  return state.customer.points - state.cart.reduce((sum, line) => sum + linePoints(line), 0);
}

const categoryOrder = ['Meals', 'Entrees', 'Sides', 'Appetizers', 'Drinks', 'Extras'];

/**
 * Fetch menu items and update loading or error feedback.
 * Rebuilds the category tab bar from /api/menu (including the redeem tab when
 * any item is redeemable), then renders the menu and cart. On failure, shows
 * the error and reveals the retry button.
 * @returns {Promise<void>}
 */
async function loadMenu() {
  $('menu-status').textContent = 'Loading the menu…';
  $('retry-menu').hidden = true;
  try {
    state.items = (await api('/api/menu')).items;
    const categories = categoryOrder.filter(c => state.items.some(i => i.category === c));
    for (const item of state.items)
      if (!categories.includes(item.category)) categories.push(item.category);
    if (state.items.some(i => i.redeem_points)) categories.push(REDEEM_TAB);
    if (!categories.includes(state.category)) state.category = categories[0];
    $('categories').replaceChildren();
    for (const category of categories) {
      const button = node('button', category);
      button.type = 'button';
      button.addEventListener('click', () => {
        state.category = category;
        renderMenu();
      });
      $('categories').append(button);
    }
    renderMenu();
    renderCart();
  } catch (error) {
    $('menu-status').textContent = error.message;
    $('retry-menu').hidden = false;
  }
}

const allergenIcons = [
  ['is_eggs', 'Eggs', 'eggsIcon'],
  ['is_fish', 'Fish', 'fishIcon'],
  ['is_milk', 'Milk', 'dairyIcon'],
  ['is_peanuts', 'Peanuts', 'peanutsIcon'],
  ['is_sesame', 'Sesame', 'sesameIcon'],
  ['is_shellfish', 'Shellfish', 'shellfishIcon'],
  ['is_soybeans', 'Soy', 'soybeansIcon'],
  ['is_tree_nuts', 'Tree nuts', 'treeNutsIcon'],
  ['is_wheat', 'Wheat', 'glutenIcon']
];

const nutritionFields = [
  ['calories', 'Calories', ''],
  ['portion_oz', 'Portion', ' oz'],
  ['calories_from_fat', 'Calories from fat', ''],
  ['total_fat_g', 'Total fat', ' g'],
  ['saturated_fat_g', 'Saturated fat', ' g'],
  ['trans_fat_g', 'Trans fat', ' g'],
  ['cholesterol_mg', 'Cholesterol', ' mg'],
  ['sodium_mg', 'Sodium', ' mg'],
  ['total_carbs_g', 'Total carbohydrates', ' g'],
  ['dietary_fiber_g', 'Dietary fiber', ' g'],
  ['sugars_g', 'Sugars', ' g'],
  ['protein_g', 'Protein', ' g']
];

/**
 * List positive allergen flags across portions.
 * Replaces the container's children with icon badges for every allergen flagged
 * on at least one record.
 * @param {HTMLElement} container - Element to fill with allergen badges.
 * @param {Array<object|null>} records - Nutrition records to scan for allergen flags.
 */
function renderAllergens(container, records) {
  container.replaceChildren();
  const badges = node('span', undefined, 'allergen-badges');
  for (const [field, label, icon] of allergenIcons) {
    if (!records.some(record => record?.[field] === true)) continue;
    const badge = node('span', undefined, 'allergen-badge');
    const image = node('img');
    image.src = '/static/allergens/' + icon + '.webp';
    image.alt = '';
    image.width = 20;
    image.height = 20;
    badge.append(image, document.createTextNode(label));
    badges.append(badge);
  }
  if (badges.children.length) {
    container.append(node('span', 'Listed allergens: ', 'sr-only'), badges);
  }
}

/**
 * Sum one database serving per selection and retain fiber values reported as <1 g.
 * Shows "Unavailable" for any field missing on a selected record.
 * @param {Array<object|null>} records - Nutrition records to total field by field.
 * @returns {HTMLDListElement} A <dl> of label/value nutrition facts.
 */
function nutritionFacts(records) {
  const list = node('dl', undefined, 'nutrition-facts');
  const format = value => value.toLocaleString('en-US', {maximumFractionDigits: 2});
  for (const [field, label, unit] of nutritionFields) {
    const upperOffset = field === 'dietary_fiber_g' ?
      records.filter(record => record?.dietary_fiber_is_less_than_1).length : 0;
    let display = 'Unavailable';
    if (records.length && records.every(record => record?.[field] != null ||
      (field === 'dietary_fiber_g' && record?.dietary_fiber_is_less_than_1))) {
      const total = records.reduce((sum, record) => sum +
        (field === 'dietary_fiber_g' && record.dietary_fiber_is_less_than_1 ?
          0 : Number(record[field])), 0);
      display = upperOffset ? (total ? format(total) + ' to ' : '') +
        '<' + format(total + upperOffset) + unit : format(total) + unit;
    }
    list.append(node('dt', label), node('dd', display));
  }
  return list;
}

/**
 * Attach item details to the current variant or meal component.
 * @param {object} item - Menu item or meal component with nutrition data.
 * @returns {HTMLButtonElement} "View more" button that fills and opens the nutrition dialog.
 */
function itemDetails(item) {
  const button = node('button', 'View more', 'outline nutrition-more');
  button.type = 'button';
  button.setAttribute('aria-label', 'View more about ' + title(item.name));
  button.addEventListener('click', () => {
    $('nutrition-title').textContent = title(item.name) + ' nutrition';
    const details = $('nutrition-details');
    details.replaceChildren();
    if (item.entree_count) {
      details.append(node('p', 'Choose a side and entrees in the meal builder to see projected nutrition and allergens.'));
    } else {
      const allergens = node('div');
      renderAllergens(allergens, [item.nutrition]);
      details.append(allergens, node('p', 'Nutrition per listed serving'),
        nutritionFacts([item.nutrition]));
    }
    details.append(node('p', 'Shared equipment may expose any item to allergens.', 'description'));
    $('nutrition-dialog').showModal();
  });
  return button;
}

/**
 * Show the current selections, including repeat portions and any missing facts.
 * Writes projected totals and allergen badges into the #meal-nutrition element.
 * @param {number[]} selections - Item IDs of the selected meal portions.
 */
function renderMealNutrition(selections) {
  const summary = $('meal-nutrition');
  if (!selections.length) {
    summary.replaceChildren(node('p', 'Select a side or entree to see projected totals.'));
    return;
  }
  const records = selections.map(id => state.items.find(item => item.id === id)?.nutrition);
  const allergens = node('div');
  renderAllergens(allergens, records);
  const count = selections.length;
  summary.replaceChildren(
    node('p', `Based on ${count} selected ${count === 1 ? 'portion' : 'portions'}.`),
    allergens, nutritionFacts(records));
}

/**
 * Keep nutrition controls outside the label that selects a meal component.
 * Adds the item photo and allergen badges to the label and pairs it with a
 * details button so the radio label stays a pure selector.
 * @param {HTMLLabelElement} label - Radio label to decorate with photo and badges.
 * @param {object} item - Meal component item with nutrition data.
 * @returns {HTMLElement} Wrapper containing the label and its details button.
 */
function mealChoice(label, item) {
  const choice = node('div', undefined, 'meal-option');
  const allergens = node('span', undefined, 'photo-allergens');
  renderAllergens(allergens, [item.nutrition]);
  label.prepend(photo(item), allergens);
  choice.append(label, itemDetails(item));
  return choice;
}

/**
 * Render category items with available meal and drink variants.
 * Groups items into cards, applies the search filter, and wires size/variant
 * selection and add/build actions. Delegates to renderRedeem for the points
 * tab and updates the pressed state of the category tabs.
 */
function renderMenu() {
  for (const button of $('categories').children) button.setAttribute('aria-pressed', String(button
    .textContent === state.category));
  if (state.category === REDEEM_TAB) {
    renderRedeem();
    return;
  }
  const term = $('search').value.trim().toLowerCase();
  const items = state.items.filter(item => item.category === state.category);
  const groups = new Map();
  for (const item of items) {
    const name = / CUB MEAL \(/i.test(item.name) ? 'Cub Meal' :
      item.category === 'Drinks' ? item.name.replace(/ - (KIDS|SMALL|MEDIUM|MEDDIUM|LARGE)$/, '') :
      item.name;
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(item);
  }
  $('menu-grid').replaceChildren();
  for (const [name, variants] of groups) {
    if (!name.toLowerCase().includes(term) && !variants.some(v => v.name.toLowerCase().includes(
        term))) continue;
    const cubMeal = name === 'Cub Meal';
    let item = variants.find(v => v.available) || variants[0];
    const card = node('article', undefined, 'card');
    const allergens = node('div', undefined, 'photo-allergens');
    renderAllergens(allergens, [item.nutrition]);
    card.append(photo({
      ...item,
      name,
      image: cubMeal ? variants.find(v => v.image)?.image : item.image
    }), allergens);
    const body = node('div', undefined, 'card-body');
    body.append(node('h3', title(name)));
    if (item.entree_count) body.append(node('p',
      `1 side + ${item.entree_count} ${item.entree_count === 1 ? 'entree' : 'entrees'}`,
      'description'));
    const bottom = node('div', undefined, 'card-bottom');
    const details = node('div');
    details.append(itemDetails(item));
    const price = node('strong', currency(item.price));
    const add = node('button', item.available ? (item.entree_count ? 'Build meal' : '+ Add') :
      'Unavailable', 'add');
    add.disabled = !item.available || !!state.pending;
    add.setAttribute('aria-label', `${item.entree_count ? 'Build' : 'Add'} ${title(name)}`);
    if (variants.length > 1) {
      const choiceLabel = cubMeal ? 'Meal' : 'Size';
      const label = node('label', choiceLabel + ' ', 'description');
      const select = node('select');
      select.setAttribute('aria-label', `${choiceLabel} for ${title(name)}`);
      for (const variant of variants) {
        const optionName = cubMeal ? variant.name.split(/ CUB MEAL \(/i)[0] : variant.name.split(
          ' - ').pop();
        const option = node('option', title(optionName) + (!variant.available ? ' (unavailable)' :
          ''));
        option.value = variant.id;
        option.selected = variant.id === item.id;
        select.append(option);
      }
      select.addEventListener('change', () => {
        item = variants.find(v => v.id === Number(select.value));
        price.textContent = currency(item.price);
        add.disabled = !item.available || !!state.pending;
        add.textContent = item.available ? (item.entree_count ? 'Build meal' : '+ Add') :
          'Unavailable';
        renderAllergens(allergens, [item.nutrition]);
        details.replaceChildren(itemDetails(item));
      });
      label.append(select);
      body.append(label);
    }
    add.addEventListener('click', () => item.entree_count ? buildMeal(item) : addLine(item, []));
    bottom.append(price, add);
    body.append(details, bottom);
    card.append(body);
    $('menu-grid').append(card);
  }
  $('menu-status').textContent = $('menu-grid').children.length ? '' :
    'No items found. Try another category or search.';
}

/**
 * Show the meals that can be redeemed with points, with the customer's balance.
 * Disables redemption when the customer is signed out, the meal is unavailable,
 * or the points left after the cart do not cover it; the status line reports
 * the balance and how points are spent.
 */
function renderRedeem() {
  const meals = state.items.filter(i => i.redeem_points)
    .sort((a, b) => a.redeem_points - b.redeem_points);
  const available = pointsAvailable();
  $('menu-grid').replaceChildren();
  for (const item of meals) {
    const card = node('article', undefined, 'card');
    const allergens = node('div', undefined, 'photo-allergens');
    renderAllergens(allergens, [item.nutrition]);
    card.append(photo(item), allergens);
    const body = node('div', undefined, 'card-body');
    body.append(node('h3', 'Free ' + title(item.name)));
    body.append(node('p', `1 side + ${item.entree_count} ${item.entree_count === 1 ? 'entree' :
      'entrees'} · ${currency(item.price)} value`, 'description'));
    const bottom = node('div', undefined, 'card-bottom');
    const cost = node('strong', `${formatPoints(item.redeem_points)} points`, 'points-price');
    const button = node('button', 'Redeem', 'add');
    if (!state.customer) {
      button.textContent = 'Log in to redeem';
      button.addEventListener('click', showWelcome);
    } else if (!item.available) {
      button.textContent = 'Unavailable';
      button.disabled = true;
    } else if (available < item.redeem_points) {
      button.textContent = `Need ${formatPoints(item.redeem_points - available)} more`;
      button.disabled = true;
    } else button.addEventListener('click', () => buildMeal(item, true));
    if (state.pending) button.disabled = true;
    button.setAttribute('aria-label', `${button.textContent}: ${title(item.name)} for ` +
      `${formatPoints(item.redeem_points)} points`);
    bottom.append(cost, button);
    body.append(itemDetails(item), bottom);
    card.append(body);
    $('menu-grid').append(card);
  }
  $('menu-status').textContent = !state.customer ?
    'Log in to redeem your rewards points for a free meal.' :
    `You have ${formatPoints(state.customer.points)} points` +
    (available !== state.customer.points ?
      ` (${formatPoints(Math.max(available, 0))} left after the meals in your cart).` : '.') +
    ' Points cover the base meal; extra portions cost more. Points are spent when you place your order.';
}

/**
 * Open the meal builder with one side and the required entrees.
 * Rebuilds the meal form with one radio group per slot and live nutrition
 * totals; submitting adds the configured meal to the cart and closes the dialog.
 * @param {object} item - Meal item with an `entree_count`.
 * @param {boolean} [redeem=false] - Whether the meal is redeemed with points.
 */
function buildMeal(item, redeem = false) {
  $('meal-title').textContent = (redeem ? 'Redeem your ' : 'Build your ') + title(item.name);
  $('meal-submit').textContent = redeem ?
    `Redeem for ${formatPoints(item.redeem_points)} points` : 'Add meal to order';
  $('meal-choices').replaceChildren();
  for (let slot = 0; slot <= item.entree_count; slot++) {
    const field = node('fieldset', undefined, 'choice-field');
    field.append(node('legend', slot === 0 ? 'Choose your side' : `Choose entree ${slot}`));
    const options = node('div', undefined, 'choice-options');
    const choices = state.items.filter(i => i.category === (slot === 0 ? 'Sides' : 'Entrees') && i
      .available && !i.entree_count && !i.name.includes('SOUP'));
    if (!choices.length) {
      $('cart-status').textContent =
        'This meal is currently unavailable: no meal choices are in stock.';
      return;
    }
    for (const choice of choices) {
      const label = node('label', undefined, 'choice-option');
      const input = node('input');
      input.type = 'radio';
      input.name = 'choice-' + slot;
      input.value = choice.id;
      input.required = true;
      label.append(input, document.createTextNode(' ' + title(choice.name)));
      options.append(mealChoice(label, choice));
    }
    field.append(options);
    $('meal-choices').append(field);
  }
  const form = $('meal-form');
  const selectedPortions = () => [...new FormData(form).values()].map(Number);
  form.onchange = () => renderMealNutrition(selectedPortions());
  renderMealNutrition([]);
  form.onsubmit = event => {
    event.preventDefault();
    addLine(item, selectedPortions(), redeem);
    $('meal-dialog').close();
  };
  $('meal-dialog').showModal();
}

/**
 * Work on a copy until the customer saves the edited meal.
 * Opens the meal dialog with per-portion swap/remove/add controls and a live
 * price; saving replaces the original cart line in place. Does nothing while a
 * checkout is pending.
 * @param {object} item - The meal's menu item (base price and entree count).
 * @param {object} line - The cart line being edited.
 */
function editMeal(item, line) {
  if (state.pending) return;
  $('meal-form').onchange = null;
  const selections = [...line.selections];
  $('meal-title').textContent = 'Edit your ' + title(item.name);
  $('meal-submit').textContent = 'Save changes';
  /**
   * Rebuild the edit dialog's choice fields, price line, and add-portion
   * controls from the working copy of the selections.
   */
  function render() {
    $('meal-choices').replaceChildren();
    const price = node('p');
    /**
     * Recalculate extras without rebuilding the choices or moving keyboard focus.
     * Portions beyond the included side and entrees add their price to the meal.
     */
    function updatePrice() {
      const included = {Sides: 1, Entrees: item.entree_count};
      let extras = 0;
      for (const id of selections) {
        const choice = state.items.find(i => i.id === id);
        if (!(included[choice?.category] > 0)) extras += Number(choice?.price || 0);
        included[choice?.category]--;
      }
      price.textContent = 'Meal price: ' + currency(
        (line.redeem ? 0 : Number(item.price)) + extras) +
        (line.redeem ? ' + ' + formatPoints(item.redeem_points) + ' points' : '');
    }
    const portions = {Sides: 0, Entrees: 0};
    selections.forEach((id, index) => {
      const choice = state.items.find(i => i.id === id);
      const category = choice?.category;
      const field = node('fieldset', undefined, 'choice-field');
      const portion = (category === 'Sides' ? 'Side ' : 'Entree ') + ++portions[category];
      field.append(node('legend', 'Change ' + portion.toLowerCase()));
      const options = node('div', undefined, 'choice-options');
      for (const option of state.items.filter(i => i.id === id ||
        (i.category === category && i.available && !i.entree_count &&
          !i.name.includes('SOUP')))) {
        const label = node('label', undefined, 'choice-option');
        const input = node('input');
        input.type = 'radio';
        input.name = 'edit-choice-' + index;
        input.value = option.id;
        input.checked = option.id === id;
        input.required = true;
        input.disabled = !option.available;
        input.addEventListener('change', () => {
          selections[index] = option.id;
          updatePrice();
          renderMealNutrition(selections);
        });
        label.append(input, document.createTextNode(' ' + title(option.name) +
          (!option.available ? ' (unavailable)' : '')));
        options.append(mealChoice(label, option));
      }
      const remove = node('button', 'Remove');
      remove.type = 'button';
      remove.setAttribute('aria-label', 'Remove ' + portion.toLowerCase());
      remove.disabled = selections.filter(selected =>
        state.items.find(i => i.id === selected)?.category === category).length <= 1;
      remove.addEventListener('click', () => { selections.splice(index, 1); render(); });
      field.append(options, remove);
      $('meal-choices').append(field);
    });
    updatePrice();
    renderMealNutrition(selections);
    $('meal-choices').append(price);
    for (const category of ['Sides', 'Entrees']) {
      const label = node('label', 'Add ' + (category === 'Sides' ? 'side ' : 'entree '));
      const select = node('select');
      for (const choice of state.items.filter(i => i.category === category && i.available &&
        !i.entree_count && !i.name.includes('SOUP'))) {
        const option = node('option', title(choice.name) + ' (' + currency(choice.price) + ')');
        option.value = choice.id;
        select.append(option);
      }
      const add = node('button', '+ Add');
      add.type = 'button';
      add.disabled = !select.options.length || selections.length >= 50;
      add.addEventListener('click', () => { selections.push(Number(select.value)); render(); });
      label.append(select, add);
      $('meal-choices').append(label);
    }
  }
  render();
  $('meal-form').onsubmit = event => {
    event.preventDefault();
    const index = state.cart.indexOf(line);
    if (state.pending || index === -1) return;
    // Replace the original meal so saving never leaves an unedited copy in the cart.
    state.cart.splice(index, 1, {...line, selections: [...selections]});
    persist();
    renderCart();
    $('meal-dialog').close();
  };
  $('meal-dialog').showModal();
}

/**
 * Add an item and its meal selections to the persisted cart.
 * Merges with an identical line (capped at quantity 20) and persists and
 * re-renders the cart. Ignored while a checkout is pending.
 * @param {object} item - Menu item being added.
 * @param {number[]} selections - Meal component item IDs; empty for plain items.
 * @param {boolean} [redeem=false] - Whether the line is redeemed with points.
 */
function addLine(item, selections, redeem = false) {
  if (state.pending) return;
  const existing = state.cart.find(line => line.id === item.id && !!line.redeem === redeem &&
    JSON.stringify(line.selections) === JSON.stringify(selections));
  if (existing) {
    if (existing.quantity < 20) existing.quantity++;
  } else state.cart.push({
    id: item.id,
    quantity: 1,
    selections,
    ...(redeem ? {
      redeem: true
    } : {})
  });
  persist();
  renderCart();
  if (state.category === REDEEM_TAB) renderMenu();
}

/**
 * Render cart lines and refresh the server-validated order quote.
 * Rebuilds the line list with quantity/edit/remove controls and requests
 * /api/quote for totals; a revision counter discards stale quote responses.
 * Shows a retry prompt instead of quoting while a checkout is pending.
 * @returns {Promise<void>}
 */
async function renderCart() {
  const revision = ++state.revision;
  state.quote = null;
  $('cart-lines').replaceChildren();
  $('cart-totals').hidden = true;
  $('review-order').disabled = true;
  $('cart-count').textContent = `${state.cart.reduce((sum, l) => sum + l.quantity, 0)} items`;
  if (!state.cart.length) {
    $('cart-lines').append(node('p',
      'Your next favorite is waiting. Add something delicious to get started.', 'empty-cart'));
    $('review-order').textContent = 'Review order';
    $('cart-status').textContent = '';
    return;
  }
  state.cart.forEach((line, index) => {
    const item = state.items.find(i => i.id === line.id);
    const row = node('div', undefined, 'cart-line');
    row.append(node('strong', item ? title(item.name) : 'Menu item #' + line.id));
    const choices = (line.selections || []).map(id => title(state.items.find(i => i.id === id)
      ?.name || 'Menu item #' + id));
    if (choices.length) row.append(node('p', choices.join(' / ')));
    if (line.redeem) row.append(node('p', `Redeemed for ${formatPoints(linePoints(line))} points · extras charged separately`,
      'redeem-note'));
    const controls = node('div', undefined, 'line-controls');
    for (const [text, delta] of [
        ['−', -1],
        ['+', 1]
      ]) {
      const button = node('button', text);
      button.setAttribute('aria-label',
        `${delta < 0 ? 'Decrease' : 'Increase'} quantity of ${item?.name || 'item'}`);
      button.disabled = !!state.pending || (delta > 0 && (line.quantity >= 20 ||
        (line.redeem && pointsAvailable() < (item?.redeem_points || 0))));
      button.addEventListener('click', () => {
        line.quantity += delta;
        if (!line.quantity) state.cart.splice(index, 1);
        persist();
        renderCart();
        if (state.category === REDEEM_TAB) renderMenu();
      });
      controls.append(button);
      if (delta < 0) controls.append(node('span', String(line.quantity)));
    }
    if (item?.entree_count) {
      const edit = node('button', 'Edit');
      edit.disabled = !!state.pending;
      edit.setAttribute('aria-label', 'Edit ' + title(item.name));
      edit.addEventListener('click', () => editMeal(item, line));
      controls.append(edit);
    }
    const remove = node('button', 'Remove', 'remove');
    remove.disabled = !!state.pending;
    remove.setAttribute('aria-label', `Remove ${item?.name || 'item'} from order`);
    remove.addEventListener('click', () => {
      state.cart.splice(index, 1);
      persist();
      renderCart();
      if (state.category === REDEEM_TAB) renderMenu();
    });
    controls.append(remove);
    row.append(controls);
    $('cart-lines').append(row);
  });
  if (state.pending) {
    $('cart-status').textContent =
      'An order is awaiting confirmation. Retry to check its status without placing it twice.';
    $('review-order').textContent = 'Retry order confirmation';
    $('review-order').disabled = false;
    return;
  }
  $('review-order').textContent = 'Review order';
  $('cart-status').textContent = 'Checking prices and availability…';
  try {
    const quote = await api('/api/quote', {
      cart: state.cart
    });
    if (revision !== state.revision) return;
    state.quote = quote;
    for (const key of ['subtotal', 'tax', 'total']) $(key).textContent = currency(quote[key]);
    renderPointsEstimate();
    $('redeem-row').hidden = !quote.points_redeemed;
    if (quote.points_redeemed) $('redeem-total').textContent =
      '−' + formatPoints(quote.points_redeemed);
    $('cart-totals').hidden = false;
    $('cart-status').textContent = '';
    $('review-order').disabled = false;
  } catch (error) {
    if (revision === state.revision) $('cart-status').textContent = error.message;
  }
}
$('review-order').addEventListener('click', () => {
  if (!state.customer && !state.guest) {
    showWelcome();
    return;
  }
  const quote = state.pending?.quote || state.quote;
  if (!quote) return;
  $('checkout-summary').replaceChildren();
  for (const line of quote.lines) {
    $('checkout-summary').append(node('p',
      `${line.quantity} × ${title(line.name)} — ${line.redeemed ? `${currency(line.line_total)} + ${formatPoints(line.points_cost)} points` : currency(line.line_total)}${line.choice_names.length ? '\n' + line.choice_names.map(title).join(' / ') : ''}`
      ));
  }
  $('checkout-summary').append(node('strong', 'Total including tax: ' + currency(quote.total)));
  if (quote.points_redeemed) $('checkout-summary').append(node('p',
    `${formatPoints(quote.points_redeemed)} points will be redeemed from your balance.`, 'earn-note'));
  if (state.customer) $('checkout-summary').append(node('p',
    `You'll earn ${formatPoints(pointsFor(quote.subtotal, state.customer.points_per_dollar))} ` +
    `rewards points (${state.customer.points_per_dollar} per $1 before tax).`, 'earn-note'));
  showPaymentChoice(quote);
  $('checkout-status').textContent = '';
  $('place-order').textContent = state.pending ? 'Retry confirmation' : 'Place order';
  $('checkout-dialog').showModal();
});
$('place-order').addEventListener('click', async () => {
  if (state.busy) return;
  if (!state.pending && !state.quote) return;
  const due = (state.pending?.quote || state.quote).total !== '0.00';
  const payment = paymentInputs().find(input => input.checked)?.value;
  if (!state.pending && due && !payment) {
    $('checkout-status').textContent = 'Choose how you will pay.';
    paymentInputs()[0].focus();
    return;
  }
  state.busy = true;
  $('place-order').disabled = true;
  if (!state.pending) {
    state.pending = {
      cart: structuredClone(state.cart),
      expected_total: state.quote.total,
      checkout_key: crypto.randomUUID(),
      quote: state.quote,
      ...(due ? {payment_method: payment} : {})
    };
    if (due) {
      try {
        localStorage.setItem('panda-payment', JSON.stringify(payment));
      } catch {
        // Remembering the choice is only a convenience.
      }
    }
  }
  persist();
  for (const input of paymentInputs()) input.disabled = true;
  renderMenu();
  renderCart();
  $('checkout-status').textContent = 'Sending your order…';
  try {
    const receipt = await api('/api/orders', state.pending);
    state.cart = [];
    state.pending = null;
    persist();
    $('checkout-dialog').close();
    $('receipt-message').textContent =
      `Order #${receipt.order_id} has been placed. Your total is ${currency(receipt.total)}. ` +
      (receipt.total === '0.00' ? "There's nothing to pay." :
        PAYMENT_INSTRUCTIONS[receipt.payment_method] || 'Please pay at the counter.');
    const reward = receipt.rewards;
    const previousTier = state.customer?.tier;
    $('receipt-rewards').hidden = !reward;
    if (reward) $('receipt-rewards').textContent =
      (reward.points_redeemed ? `You redeemed ${formatPoints(reward.points_redeemed)} points. ` : '') +
      (reward.points_earned || !reward.points_redeemed ?
        `You earned ${formatPoints(reward.points_earned)} points. ` : '') +
      `Your balance is ${formatPoints(reward.points_balance)} points.` +
      (previousTier && reward.tier !== previousTier ? ` Congratulations, you're now ${reward.tier}!` : '');
    $('receipt-dialog').showModal();
    if (reward) loadIdentity().catch(() => {
      /* The header refreshes on the next page load. */ });
    renderMenu();
    renderCart();
  } catch (error) {
    // A lost response may hide a committed order. Keep the same request key on retry.
    if ([400, 401, 403, 409].includes(error.status)) {
      state.pending = null;
      persist();
      $('checkout-dialog').close();
      renderMenu();
      await renderCart();
      $('cart-status').textContent = error.message;
      if (error.status === 401) showWelcome();
    } else {
      $('checkout-status').textContent = error.message;
      $('place-order').textContent = 'Retry confirmation';
    }
  } finally {
    state.busy = false;
    $('place-order').disabled = false;
  }
});
$('continue-guest').addEventListener('click', async () => {
  $('continue-guest').disabled = true;
  try {
    await api('/auth/guest', {});
    await loadIdentity();
    $('welcome').close();
  } catch (error) {
    $('login-status').textContent = error.message;
  } finally {
    $('continue-guest').disabled = false;
  }
});
$('account-button').addEventListener('click', async () => {
  if (state.customer) {
    try {
      await api('/auth/logout', {});
      await loadIdentity();
    } catch (error) {
      $('cart-status').textContent = error.message;
    }
  } else showWelcome();
});
for (const button of document.querySelectorAll('[data-close]')) button.addEventListener('click',
() => {
    if (state.busy && button.dataset.close === 'checkout-dialog') return;
    $(button.dataset.close).close();
  });
$('checkout-dialog').addEventListener('cancel', event => {
  if (state.busy) event.preventDefault();
});
$('rewards-login').addEventListener('click', showWelcome);
for (const input of paymentInputs()) {
  input.addEventListener('change', () => {
    $('checkout-status').textContent = '';
  });
}
$('search').addEventListener('input', renderMenu);
$('retry-menu').addEventListener('click', loadMenu);
loadIdentity().catch(error => {
  $('cart-status').textContent = error.message;
});
loadMenu();
if (new URLSearchParams(location.search).has('auth_error')) {
  $('login-status').textContent =
    'Google sign-in could not be completed. Try again or continue as a guest.';
  showWelcome();
  history.replaceState(null, '', '/');
}

let historyRevision = 0;

/**
 * Load recent account orders and offer validated reordering.
 * Fetches /api/orders and renders each receipt with a reorder button that
 * restores the cart via /api/orders/:id/reorder after re-checking prices and
 * availability. Receipts with source 'cashier' (rang up at the register while
 * the account was attached) are labeled "In-store purchase". A revision counter
 * discards stale responses after sign-out.
 * @returns {Promise<void>}
 */
async function loadHistory() {
  const revision = ++historyRevision;
  $('history-orders').replaceChildren();
  $('history-status').textContent = 'Loading your orders…';
  $('retry-history').hidden = true;
  try {
    const data = await api('/api/orders');
    if (revision !== historyRevision || !state.customer) return;
    $('history-status').textContent = data.orders.length ? '' :
      'No orders in the past month. Purchases linked to your rewards account appear here.';
    for (const order of data.orders) {
      const card = node('article', undefined, 'past-order');
      card.append(node('h3', `Order #${order.order_id}`));
      card.append(node('p', new Date(order.placed_at).toLocaleString()));
      if (order.receipt.source === 'cashier') card.append(node('p', 'In-store purchase'));
      for (const line of order.receipt.lines) {
        card.append(node('p',
          `${line.quantity} × ${title(line.name)}${line.redeemed ? ' (redeemed)' : ''}${line.choice_names.length ? ' — ' + line.choice_names.map(title).join(' / ') : ''}`
          ));
      }
      card.append(node('p', 'Original total: ' + currency(order.receipt.total)));
      if (order.receipt.payment_method) {
        card.append(node('p',
          'Payment: ' + PAYMENT_LABELS[order.receipt.payment_method] + ' at counter'));
      }
      const reward = order.receipt.rewards;
      if (reward) card.append(node('p', [
        reward.points_redeemed ? `Redeemed ${formatPoints(reward.points_redeemed)} points` : '',
        reward.points_earned || !reward.points_redeemed ?
          `Earned ${formatPoints(reward.points_earned)} points` : ''
      ].filter(Boolean).join(' · '), 'earned'));
      const button = node('button', 'Reorder', 'button');
      button.disabled = !!state.pending || state.busy;
      button.addEventListener('click', async () => {
        if (state.pending || state.busy) return;
        if (state.cart.length && !window.confirm(
            'Replace your current cart with this previous order?')) return;
        button.disabled = true;
        $('history-status').textContent = 'Checking current prices and availability…';
        try {
          const result = await api(`/api/orders/${order.order_id}/reorder`, {});
          if (!state.customer || state.pending || state.busy) return;
          state.cart = result.cart;
          persist();
          await renderCart();
          $('history-dialog').close();
          $('cart-status').textContent =
            'Previous order restored. Review current prices before placing your order.';
          $('cart-title').scrollIntoView({
            block: 'center'
          });
        } catch (error) {
          $('history-status').textContent = error.message;
        } finally {
          button.disabled = !!state.pending || state.busy;
        }
      });
      card.append(button);
      $('history-orders').append(card);
    }
    if (state.pending) $('history-status').textContent =
      'Confirm your pending checkout before reordering.';
  } catch (error) {
    if (revision !== historyRevision) return;
    $('history-status').textContent = error.message;
    $('retry-history').hidden = false;
  }
}
$('history-button').addEventListener('click', () => {
  $('history-dialog').showModal();
  loadHistory();
});
$('retry-history').addEventListener('click', loadHistory);
