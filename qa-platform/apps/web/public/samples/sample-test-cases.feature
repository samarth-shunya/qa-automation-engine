# QA Automation Engine — Test Case Template (Gherkin / .feature)
# ---------------------------------------------------------------------------
# Each "Scenario:" is ONE test case. The Given / When / Then / And lines are
# the steps, written in plain English. Replace the button, field and screen
# names below with the EXACT text your app shows on screen.
# ---------------------------------------------------------------------------

Feature: Core app flows

  Scenario: App launches to the home screen
    Given I open the app
    Then I should see Home screen

  Scenario: Log in with a mobile number and OTP
    Given I open the app
    When I tap Login
    And I enter mobile number
    And I tap Send OTP
    And I enter OTP
    And I tap Verify
    Then I should see Home screen

  Scenario: Search for a product
    When I tap Search
    And I enter search term
    Then I should see search results

  Scenario: Add a product to the cart
    When I tap first product
    And I tap Add to Cart
    Then I should see item added to cart
